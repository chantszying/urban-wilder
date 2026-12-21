import os
import re
import json
import html
import time
import unicodedata
from datetime import datetime
import requests

ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN")
IG_USER_ID = os.getenv("IG_USER_ID")
SITE_URL = "https://chantszying.github.io/urban-wilder"
POSTS_DIR = "posts"
SITEMAP_FILE = "sitemap.xml"

# 多分頁設定（Blogs 同時收錄 #urbanwildertravel 與 #urbanwilderblog）
FEED_CONFIGS = [
    {
        "file_path": "_includes/TravelBlog.html",
        "hashtags": ["#urbanwildertravel", "#urbanwilderblog"],
        "start_tag": "<!-- IG_TRAVEL_POSTS_START -->",
        "end_tag": "<!-- IG_TRAVEL_POSTS_END -->",
        "back_url": "../travel.html",
        "back_label": "返回旅遊日誌",
        "cover_img_id": "home-cover-travel",
        "is_travel_blog": True
    },
    {
        "file_path": "_includes/Project.html",
        "hashtags": ["#urbanwilderproject"],
        "start_tag": "<!-- IG_PROJECT_POSTS_START -->",
        "end_tag": "<!-- IG_PROJECT_POSTS_END -->",
        "back_url": "../project.html",
        "back_label": "返回小小企劃",
        "cover_img_id": "home-cover-project",
        "is_travel_blog": False
    }
]

# Gallery 類別設定（Film Photo 保留所有底片照，包含貓狗底片照）
GALLERY_CONFIG = {
    "file_path": "_includes/MyGallery.html",
    "start_tag": "<!-- IG_GALLERY_POSTS_START -->",
    "end_tag": "<!-- IG_GALLERY_POSTS_END -->",
    "cover_img_id": "home-cover-gallery",
    "categories": [
        {"title": "Film Photo", "hashtags": ["#urbanwilderfilm"]},
        {"title": "Cat & Dog", "hashtags": ["#urbanwilderdog", "#urbanwilderdogs", "#urbanwildercat", "#urbanwildercats"]},
        {"title": "Bee & Wasp", "hashtags": ["#urbanwilderwasps", "#urbanwilderbees"]},
        {"title": "Butterfly", "hashtags": ["#urbanwilderbutterfly"]}
    ]
}

# 快取已查詢過的地點，避免重複發送請求
COUNTRY_CACHE = {}

# 非學名的常見英文片語／標籤過濾清單
NON_SPECIES_WORDS = {
    "urban", "wilder", "film", "photo", "photography", "canon", "nikon", "sony",
    "kodak", "fuji", "fujifilm", "fujicolor", "ultramax", "portra", "gold",
    "hong", "kong", "lingnan", "university", "tokyo", "japan", "taiwan", "nepal",
    "korea", "seoul", "china", "huizhou", "yilan", "banqiao", "shikoku",
    "field", "work", "nature", "wildlife", "macro", "insect", "insects",
    "bee", "bees", "wasp", "wasps", "butterfly", "butterflies", "cat", "dog",
    "june", "july", "august", "september", "october", "november", "december",
    "january", "february", "march", "april", "may", "camera", "lens", "megatoni",
    "production", "scan", "develop", "print", "cyanotype", "blue", "print",
    "follow", "liked", "others", "start", "conversation", "comments", "eastern",
    "common", "tailed", "lemon", "indian", "bluebottle"
}

def normalize_text(text):
    """將 Unicode 數學粗體/斜體字元轉換為標準英數字，利於 Google 建立索引"""
    if not text:
        return ""
    return unicodedata.normalize("NFKC", text)

def is_likely_latin_epithet(word):
    """根據拉丁文詞形特徵判斷是否為拉丁種小名"""
    w = word.lower()
    if any(ch in w for ch in ("k", "w")) or w.endswith("y") or w.endswith("le"):
        return False
    latin_endings = (
        "us", "a", "um", "is", "e", "i", "ae", "ii", "orum", "arum",
        "ens", "ans", "or", "er", "ex", "ix", "ox", "on", "es", "os", "as"
    )
    return w.endswith(latin_endings)

def extract_taxon_info(caption):
    """
    從 Bee & Wasp / Butterfly 貼文中自動辨識：
    1. 優先抽取括號 (...) / （...）內的拉丁學名（自動合併跨行換行，如 '(Graphium\\nsarpedon)'）
    2. 抓取同段落的中文俗名／屬名（如 '青鳳蝶'、'東方蜜蜂'、'無墊蜂屬'）
    3. 支援 Genus + sp. 屬名寫法與無括號寫法
    回傳 (zh_name, latin_name, plain_suffix)
    """
    if not caption:
        return "", "", ""

    body_lines = []
    for line in caption.splitlines():
        s = line.strip()
        if not s or re.fullmatch(r'[\s.·•。]*', s):
            continue
        if s.startswith('#') or s.startswith('📍'):
            break
        body_lines.append(s)

    header_block = " ".join(body_lines)
    header_block = re.sub(r'\(\s*([^)]+?)\s*\)', lambda m: '(' + re.sub(r'\s+', ' ', m.group(1)) + ')', header_block)
    header_block = re.sub(r'（\s*([^）]+?)\s*）', lambda m: '（' + re.sub(r'\s+', ' ', m.group(1)) + '）', header_block)

    # 擷取中文名稱
    zh_name = ""
    m_zh = re.search(r'([\u4e00-\u9fff]{2,12})', header_block)
    if m_zh and all(k not in m_zh.group(1) for k in ("香港", "攝影", "昆蟲", "路邊", "公園")):
        zh_name = m_zh.group(1).strip()

    # 1. 最優先：檢查括號 (...) / （...）內的拉丁學名或屬名（例如 '(Graphium sarpedon)' 或 '(Apis cerana)'）
    for paren_m in re.finditer(r'[(（]([^)）]+)[)）]', header_block):
        inside = paren_m.group(1).strip()
        m_sp = re.match(r'^([A-Z][a-z]{2,})\s+(spp?\.?)$', inside)
        if m_sp and m_sp.group(1).lower() not in NON_SPECIES_WORDS:
            sp_suf = m_sp.group(2) if m_sp.group(2).endswith('.') else m_sp.group(2) + '.'
            return zh_name, m_sp.group(1), sp_suf

        m_bin = re.match(r'^([A-Z][a-z]{2,})\s+([a-z]{3,})$', inside)
        if m_bin and m_bin.group(1).lower() not in NON_SPECIES_WORDS:
            return zh_name, f"{m_bin.group(1)} {m_bin.group(2)}", ""

        m_gen = re.match(r'^([A-Z][a-z]{2,})$', inside)
        if m_gen and m_gen.group(1).lower() not in NON_SPECIES_WORDS:
            return zh_name, m_gen.group(1), "sp."

    # 2. 無括號時的 Genus + sp. 寫法（例如：無墊蜂屬 Amegilla sp）
    m_sp = re.search(r'(?<![#\w])([A-Z][a-z]{2,})\s+(spp?\.?)(?![\w])', header_block)
    if m_sp and m_sp.group(1).lower() not in NON_SPECIES_WORDS:
        sp_suf = m_sp.group(2) if m_sp.group(2).endswith('.') else m_sp.group(2) + '.'
        return zh_name, m_sp.group(1), sp_suf

    # 3. 無括號時的標準二名法（例如：黃紋泥蜂 Sceliphron deforme）
    for m_bin in re.finditer(r'(?<![#\w])([A-Z][a-z]{2,})\s+([a-z]{3,})(?![\w])', header_block):
        genus, second_word = m_bin.group(1), m_bin.group(2)
        if genus.lower() not in NON_SPECIES_WORDS and second_word.lower() not in NON_SPECIES_WORDS:
            if is_likely_latin_epithet(second_word):
                return zh_name, f"{genus} {second_word}", ""

    # 4. 僅有英文俗名（例如：統帥青鳳蝶 Tailed jay）
    for m_en in re.finditer(r'(?<![#\w])([A-Z][a-z]{2,})\s+([a-z]{3,})(?![\w])', header_block):
        w1, w2 = m_en.group(1), m_en.group(2)
        if w1.lower() not in NON_SPECIES_WORDS and w2.lower() not in NON_SPECIES_WORDS:
            return zh_name, "", f"{w1} {w2}"

    # 5. 中文屬名/俗名後只接單一拉丁屬名（例如：無墊蜂屬 Amegilla）
    if zh_name:
        for m_g in re.finditer(r'(?<![#\w])([A-Z][a-z]{2,})(?![\w])', header_block):
            genus = m_g.group(1)
            if genus.lower() not in NON_SPECIES_WORDS:
                return zh_name, genus, "sp."

    # 6. 從 Hashtag 補抓
    zh_fallback = ""
    for line in body_lines:
        m_zh_fb = re.search(r'([\u4e00-\u9fff]{2,10}(?:蜂|蝶|屬))', line)
        if m_zh_fb and all(k not in m_zh_fb.group(1) for k in ("香港", "攝影", "昆蟲")):
            zh_fallback = m_zh_fb.group(1)
            break

    for tag_match in re.finditer(r'#([A-Za-z]{5,})', caption):
        tag = tag_match.group(1)
        tag_low = tag.lower()
        if tag_low.startswith("urbanwilder") or any(w in tag_low for w in ("kodak", "fuji", "canon", "sony", "nikon", "film", "macro", "photo", "butterfly", "wasps", "bees", "insect", "wildlife", "hk")):
            continue
        camel = re.match(r'^([A-Z][a-z]{2,})([A-Z][a-z]{2,})$', tag)
        if camel:
            g, s = camel.group(1), camel.group(2).lower()
            if g.lower() not in NON_SPECIES_WORDS and s not in NON_SPECIES_WORDS:
                if is_likely_latin_epithet(s):
                    return zh_fallback, f"{g} {s}", ""
                return zh_fallback, "", f"{g} {s}"
        if tag[0].isupper() and tag_low not in NON_SPECIES_WORDS:
            return zh_fallback, tag, "sp."

    return "", "", ""

def format_caption_html(caption):
    """移除開頭佔位用的句點 '.'，並將 IG 裝飾分隔線轉換成乾淨的 HTML <hr>"""
    if not caption:
        return ""

    lines = caption.splitlines()
    while lines and re.fullmatch(r'[\s.·•。]*', lines[0]):
        lines.pop(0)

    output_parts = []
    for line in lines:
        stripped = line.strip()
        has_repeated_ornament = bool(
            re.search(r'(?:[─—–\-_═〰~]\s*){3,}', stripped)
            or re.search(r'(?:\.:|\*・|・°|⋆⋅){2,}', stripped)
        )
        has_normal_text = bool(re.search(r'[A-Za-z0-9\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]', stripped))

        if stripped and has_repeated_ornament and not has_normal_text:
            if not output_parts or output_parts[-1] != '<hr class="post-divider">':
                output_parts.append('<hr class="post-divider">')
        else:
            output_parts.append(html.escape(line))

    html_chunks = []
    for part in output_parts:
        if part == '<hr class="post-divider">':
            while html_chunks and html_chunks[-1] == '<br>':
                html_chunks.pop()
            html_chunks.append(part)
        else:
            if html_chunks and html_chunks[-1] != '<hr class="post-divider">':
                html_chunks.append('<br>')
            html_chunks.append(part)

    return "".join(html_chunks)

def extract_shortcode(permalink, post_id):
    """從 IG 網址擷取短代碼作為獨立網頁檔名 (例如 DcIVh4Djw7l)"""
    match = re.search(r'/(?:p|reel)/([^/]+)/?', permalink or '')
    if match:
        return match.group(1)
    return str(post_id)

def extract_location(caption):
    """擷取 📍 | 後方的地點名稱（支援地點開頭帶有 # 標籤，如 📍 | #九龍清真寺, Hong Kong）"""
    location_match = re.search(r'📍\s*\|\s*([^\n\r]+)', caption)
    if location_match:
        raw_loc = location_match.group(1).strip()
        cleaned_loc = re.sub(r'(?:^|\s)#+', ' ', raw_loc).strip()
        return re.sub(r'\s+', ' ', cleaned_loc)
    return ""

def extract_country(location_name):
    """透過 OpenStreetMap 自動將城市／地區轉換為統一的英文國家名，並將 Hong Kong / 香港 獨立列為 Hong Kong"""
    if not location_name:
        return "Other"

    loc_clean = location_name.strip()
    if loc_clean in COUNTRY_CACHE:
        return COUNTRY_CACHE[loc_clean]

    if re.search(r'(?:hong\s*kong|香港)', loc_clean, flags=re.IGNORECASE):
        COUNTRY_CACHE[loc_clean] = "Hong Kong"
        return "Hong Kong"

    query = loc_clean.replace("惠洲", "惠州")

    try:
        resp = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={
                "q": query,
                "format": "json",
                "addressdetails": 1,
                "limit": 1,
                "accept-language": "en"
            },
            headers={"User-Agent": "UrbanWilderBlog/1.0 (chantszying.github.io)"},
            timeout=10
        )
        time.sleep(1.1)

        if resp.status_code == 200 and resp.json():
            country = resp.json()[0].get("address", {}).get("country")
            if country:
                COUNTRY_CACHE[loc_clean] = country
                return country
    except Exception as e:
        print(f"⚠️ 地點自動辨識失敗 ({loc_clean})：{e}")

    fallback = loc_clean.split(",")[-1].strip() if "," in loc_clean else loc_clean
    COUNTRY_CACHE[loc_clean] = fallback
    return fallback

def extract_clean_title(caption, location_name=""):
    """自動擷取貼文第一句有效文字，並結合地點組成 SEO 標題"""
    lines = [line.strip() for line in caption.splitlines() if line.strip() and not re.fullmatch(r'[\s.·•。]*', line)]
    first_line = lines[0] if lines else "Urban Wilder Post"
    clean_first = re.sub(r'^[.\s]+', '', first_line)[:45]
    if location_name and location_name not in clean_first:
        return f"{location_name}｜{clean_first}"
    return clean_first

def build_meta_description(caption):
    """清除換行與 hashtag，擷取前 150 字作為 Meta Description"""
    text = re.sub(r'#\S+', '', caption)
    text = re.sub(r'\s+', ' ', text).strip()
    text = re.sub(r'^[.\s]+', '', text)
    return text[:150] + ("..." if len(text) > 150 else "")

def get_first_image_url(post):
    """取得貼文第一張有效圖片網址（自動略過 mp4 影片）"""
    if post.get('media_type') == 'CAROUSEL_ALBUM':
        for child in post.get('children', {}).get('data', []):
            child_url = child.get('media_url', '')
            if child_url and '.mp4' not in child_url:
                return child_url
    media_url = post.get('media_url', '')
    if media_url and '.mp4' not in media_url:
        return media_url
    return ''

def update_home_cover_url(posts, img_id):
    """從該分類貼文中找出最多 Likes 且有圖片的貼文，直接將 IG 圖片網址寫入 _includes/Home.html"""
    home_file = "_includes/Home.html"
    if not img_id or not os.path.exists(home_file):
        return

    valid_posts = [(p, get_first_image_url(p)) for p in posts]
    valid_posts = [(p, url) for p, url in valid_posts if url]
    if not valid_posts:
        print(f"⚠️ {img_id}：找不到可用圖片，略過更新封面。")
        return

    top_post, top_img_url = max(valid_posts, key=lambda item: item[0].get('like_count') or 0)
    likes = top_post.get('like_count') or 0

    with open(home_file, 'r', encoding='utf-8') as f:
        home_data = f.read()

    pattern = rf'(<img\s+id="{re.escape(img_id)}"\s+src=")[^"]*(")'
    if re.search(pattern, home_data):
        home_data = re.sub(pattern, rf'\g<1>{top_img_url}\g<2>', home_data)
        with open(home_file, 'w', encoding='utf-8') as f:
            f.write(home_data)
        print(f"🏆 已直接更新首頁封面 {img_id}（最高讚數：{likes} likes）")
    else:
        print(f"⚠️ 在 {home_file} 中找不到 id=\"{img_id}\"")

def generate_post_page(shortcode, title, description, location_name, image_urls, formatted_caption, permalink, timestamp, back_url, back_label):
    """為單篇貼文生成獨立的 SEO HTML 頁面（支援左右滑動照片與指示點）"""
    os.makedirs(POSTS_DIR, exist_ok=True)
    post_url = f"{SITE_URL}/{POSTS_DIR}/{shortcode}.html"
    pub_date = (timestamp or datetime.utcnow().isoformat())[:10]
    cover_img = image_urls[0] if image_urls else f"{SITE_URL}/Image/Profile.jpeg"

    json_ld = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": title,
        "description": description,
        "image": image_urls if image_urls else [cover_img],
        "datePublished": pub_date,
        "author": {
            "@type": "Person",
            "name": "Chan Tsz Ying",
            "url": f"{SITE_URL}/"
        },
        "mainEntityOfPage": {
            "@type": "WebPage",
            "@id": post_url
        }
    }
    json_ld_str = json.dumps(json_ld, ensure_ascii=False, indent=2)

    photos_html = ""
    for idx, img_url in enumerate(image_urls, start=1):
        photos_html += f"""
                <figure class="post-figure">
                    <img src="{img_url}" alt="{html.escape(title)} - Photo {idx}" loading="lazy">
                </figure>"""

    total_imgs = len(image_urls)
    if total_imgs > 1:
        dots_items = "".join(
            f'<button type="button" class="carousel-dot{" active" if i == 0 else ""}" aria-label="Photo {i+1}"></button>'
            for i in range(total_imgs)
        )
        controls_html = f"""
            <div class="carousel-controls">
                <div class="carousel-dots" id="post-carousel-dots">{dots_items}</div>
                <div class="carousel-counter" id="post-carousel-counter">1 / {total_imgs}</div>
            </div>"""
        nav_arrows_html = """
            <button type="button" class="carousel-arrow prev" id="post-prev-btn" aria-label="Previous photo">‹</button>
            <button type="button" class="carousel-arrow next" id="post-next-btn" aria-label="Next photo">›</button>"""
    else:
        controls_html = ""
        nav_arrows_html = ""

    loc_badge = f'<div class="post-location"><i class="fa-solid fa-location-dot"></i> {html.escape(location_name)}</div>' if location_name else ""

    page_html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{html.escape(title)} | Tsz Ying @Urban.Wilder</title>
    <meta name="description" content="{html.escape(description)}">
    <link rel="canonical" href="{post_url}">
    <meta property="og:title" content="{html.escape(title)}">
    <meta property="og:description" content="{html.escape(description)}">
    <meta property="og:image" content="{cover_img}">
    <meta property="og:url" content="{post_url}">
    <meta property="og:type" content="article">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <script type="application/ld+json">
{json_ld_str}
    </script>
    <style>
        :root {{
            --primary: #173b3c;
            --accent: #5e8b8c;
            --bg: #f2f7f8;
            --card-bg: #ffffff;
            --text: #2c3e3e;
            --text-light: #7a8f8f;
        }}
        body {{
            font-family: 'Georgia', Cambria, "Times New Roman", Times, serif;
            margin: 0;
            padding: 0;
            background-color: var(--bg);
            color: var(--text);
            line-height: 1.8;
        }}
        header {{
            background-color: var(--primary);
            color: #fff;
            padding: 1.8rem 20px;
            text-align: center;
        }}
        header a {{
            color: #d1e2e3;
            text-decoration: none;
            font-size: 14px;
            letter-spacing: 1px;
        }}
        header a:hover {{ color: #fff; text-decoration: underline; }}
        .container {{
            max-width: 820px;
            margin: 35px auto;
            padding: 0 20px;
        }}
        article.card {{
            background: var(--card-bg);
            padding: 35px;
            border-radius: 8px;
            box-shadow: 0 4px 20px rgba(0,0,0,0.05);
            border: 1px solid rgba(23, 59, 60, 0.06);
        }}
        h1 {{
            color: var(--primary);
            font-size: 1.9rem;
            margin: 0 0 12px 0;
            line-height: 1.4;
        }}
        .post-meta {{
            display: flex;
            flex-wrap: wrap;
            gap: 15px;
            color: var(--text-light);
            font-size: 14px;
            margin-bottom: 25px;
            padding-bottom: 15px;
            border-bottom: 1px solid rgba(0,0,0,0.08);
        }}
        .post-location {{
            color: var(--accent);
            font-weight: bold;
        }}
        .post-carousel-wrapper {{
            position: relative;
            margin-bottom: 28px;
        }}
        .post-gallery {{
            display: flex;
            overflow-x: auto;
            scroll-snap-type: x mandatory;
            scroll-behavior: smooth;
            border-radius: 8px;
            background: #f9f9f9;
            scrollbar-width: none;
        }}
        .post-gallery::-webkit-scrollbar {{
            display: none;
        }}
        .post-figure {{
            flex: 0 0 100%;
            width: 100%;
            scroll-snap-align: center;
            margin: 0;
            display: flex;
            align-items: center;
            justify-content: center;
            min-height: 320px;
            background: #f9f9f9;
        }}
        .post-figure img {{
            max-width: 100%;
            max-height: 72vh;
            width: auto;
            height: auto;
            display: block;
            object-fit: contain;
        }}
        .carousel-arrow {{
            position: absolute;
            top: 50%;
            transform: translateY(-50%);
            width: 36px;
            height: 36px;
            border-radius: 50%;
            border: none;
            background: rgba(23, 59, 60, 0.72);
            color: #fff;
            font-size: 20px;
            line-height: 1;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            z-index: 5;
            transition: background 0.2s;
        }}
        .carousel-arrow:hover {{ background: rgba(23, 59, 60, 0.95); }}
        .carousel-arrow.prev {{ left: 10px; }}
        .carousel-arrow.next {{ right: 10px; }}
        .carousel-controls {{
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 6px;
            margin-top: 12px;
        }}
        .carousel-dots {{
            display: flex;
            justify-content: center;
            flex-wrap: wrap;
            gap: 7px;
        }}
        .carousel-dot {{
            width: 8px;
            height: 8px;
            border-radius: 50%;
            border: none;
            padding: 0;
            background: #cbd6d6;
            cursor: pointer;
            transition: transform 0.2s, background-color 0.2s;
        }}
        .carousel-dot.active {{
            background: var(--primary);
            transform: scale(1.3);
        }}
        .carousel-counter {{
            font-family: sans-serif;
            font-size: 12px;
            color: var(--text-light);
            letter-spacing: 1px;
        }}
        .post-body {{
            font-size: 15.5px;
            color: var(--text);
            word-break: break-word;
        }}
        hr.post-divider {{
            border: none;
            border-top: 1px solid rgba(23, 59, 60, 0.2);
            margin: 18px 0;
        }}
        .post-actions {{
            margin-top: 35px;
            padding-top: 20px;
            border-top: 1px solid rgba(0,0,0,0.08);
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            gap: 15px;
        }}
        .btn {{
            display: inline-block;
            background: var(--accent);
            color: #fff;
            padding: 10px 22px;
            text-decoration: none;
            border-radius: 4px;
            font-size: 14px;
            font-family: sans-serif;
            font-weight: bold;
        }}
        .btn:hover {{ background: #4a7273; }}
        .btn-outline {{
            background: transparent;
            color: var(--primary);
            border: 1.5px solid var(--primary);
        }}
        .btn-outline:hover {{ background: var(--primary); color: #fff; }}
        @media (max-width: 768px) {{
            article.card {{ padding: 22px 16px; }}
            h1 {{ font-size: 1.45rem; }}
            .carousel-arrow {{ width: 30px; height: 30px; font-size: 18px; }}
        }}
    </style>
</head>
<body>
    <header>
        <a href="{back_url}"><i class="fa-solid fa-arrow-left"></i> Back to Urban.Wilder</a>
    </header>
    <main class="container">
        <article class="card">
            <h1>{html.escape(title)}</h1>
            <div class="post-meta">
                {loc_badge}
                <div><i class="fa-regular fa-calendar"></i> {pub_date}</div>
            </div>
            <div class="post-carousel-wrapper">
                {nav_arrows_html}
                <div class="post-gallery" id="post-gallery">{photos_html}
                </div>
                {controls_html}
            </div>
            <div class="post-body">
                {formatted_caption}
            </div>
            <div class="post-actions">
                <a href="{back_url}" class="btn btn-outline">← {back_label}</a>
                <a href="{permalink}" target="_blank" rel="noopener" class="btn"><i class="fa-brands fa-instagram"></i> 在 Instagram 查看原文</a>
            </div>
        </article>
    </main>
    <script>
    (function () {{
        const gallery = document.getElementById('post-gallery');
        const dots = document.querySelectorAll('#post-carousel-dots .carousel-dot');
        const counter = document.getElementById('post-carousel-counter');
        const prevBtn = document.getElementById('post-prev-btn');
        const nextBtn = document.getElementById('post-next-btn');
        if (!gallery || dots.length <= 1) return;

        let currentIndex = 0;
        const total = dots.length;

        function updateUI(idx) {{
            currentIndex = idx;
            dots.forEach((d, i) => d.classList.toggle('active', i === idx));
            if (counter) counter.textContent = (idx + 1) + ' / ' + total;
        }}

        function goTo(idx) {{
            const target = Math.max(0, Math.min(total - 1, idx));
            gallery.scrollTo({{ left: target * gallery.clientWidth, behavior: 'smooth' }});
        }}

        gallery.addEventListener('scroll', function () {{
            const idx = Math.round(gallery.scrollLeft / gallery.clientWidth);
            if (idx !== currentIndex && idx >= 0 && idx < total) {{
                updateUI(idx);
            }}
        }}, {{ passive: true }});

        dots.forEach((dot, idx) => dot.addEventListener('click', () => goTo(idx)));
        if (prevBtn) prevBtn.addEventListener('click', () => goTo(currentIndex - 1));
        if (nextBtn) nextBtn.addEventListener('click', () => goTo(currentIndex + 1));
    }})();
    </script>
</body>
</html>
"""
    file_path = os.path.join(POSTS_DIR, f"{shortcode}.html")
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(page_html)
    return post_url, pub_date

def update_sitemap(post_entries):
    """自動更新 sitemap.xml，收錄首頁、各主分頁與所有獨立文章頁"""
    today = datetime.utcnow().strftime("%Y-%m-%d")
    urls_xml = f"""  <url>
    <loc>{SITE_URL}/</loc>
    <lastmod>{today}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>\n"""

    for page in ["travel.html", "project.html", "gallery.html", "cameras.html"]:
        if os.path.exists(page):
            urls_xml += f"""  <url>
    <loc>{SITE_URL}/{page}</loc>
    <lastmod>{today}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.9</priority>
  </url>\n"""

    for post_url, pub_date in post_entries:
        urls_xml += f"""  <url>
    <loc>{post_url}</loc>
    <lastmod>{pub_date}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.8</priority>
  </url>\n"""

    sitemap_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{urls_xml}</urlset>
"""
    with open(SITEMAP_FILE, "w", encoding="utf-8") as f:
        f.write(sitemap_content)
    print(f"✅ 已更新 {SITEMAP_FILE}（共收錄 {len(post_entries)} 篇獨立文章）")

def fetch_ig_posts():
    print("開始抓取 Instagram 所有歷史貼文（含讚數、多張照片與自動翻頁）...")
    all_posts = []
    url = f"https://graph.facebook.com/v18.0/{IG_USER_ID}/media?fields=id,caption,media_url,permalink,timestamp,media_type,like_count,children{{media_url}}&access_token={ACCESS_TOKEN}&limit=100"
    
    while url:
        response = requests.get(url)
        if response.status_code != 200:
            print("❌ 抓取失敗：", response.text)
            break
        
        data = response.json()
        posts = data.get('data', [])
        all_posts.extend(posts)
        print(f"已累計抓取 {len(all_posts)} 篇貼文...")
        
        paging = data.get('paging', {})
        url = paging.get('next')
        
    print(f"歷史貼文抓取完畢，總共取得 {len(all_posts)} 篇貼文。")
    return all_posts

def update_html():
    posts = fetch_ig_posts()
    sitemap_entries = []
    generated_shortcodes = set()

    # ====== 1. 處理 Blogs (#urbanwildertravel + #urbanwilderblog) & Project Feed ======
    for config in FEED_CONFIGS:
        file_path = config["file_path"]
        target_hashtags = [t.lower() for t in config["hashtags"]]
        start_tag = config["start_tag"]
        end_tag = config["end_tag"]
        back_url = config["back_url"]
        back_label = config["back_label"]
        cover_img_id = config.get("cover_img_id")
        is_travel_blog = config.get("is_travel_blog", False)
        
        if not os.path.exists(file_path):
            print(f"❌ 錯誤：找不到檔案 {file_path}")
            continue

        with open(file_path, 'r', encoding='utf-8') as f:
            file_data = f.read()

        cards_html = []
        matched_posts = []
        post_count = 0

        for post in posts:
            raw_caption = post.get('caption') or ''
            raw_lower = raw_caption.lower()
            if not any(tag in raw_lower for tag in target_hashtags):
                continue

            matched_posts.append(post)
            caption = normalize_text(raw_caption)
            permalink = post.get('permalink', '')
            timestamp = post.get('timestamp', '')
            shortcode = extract_shortcode(permalink, post.get('id', post_count))

            image_urls = []
            media_type = post.get('media_type', '')
            if media_type == 'CAROUSEL_ALBUM':
                children = post.get('children', {}).get('data', [])
                for child in children:
                    child_url = child.get('media_url', '')
                    if child_url and '.mp4' not in child_url:
                        image_urls.append(child_url)
            if not image_urls and post.get('media_url') and '.mp4' not in post.get('media_url', ''):
                image_urls.append(post.get('media_url'))

            location_name = extract_location(caption)
            country_name = extract_country(location_name)
            city_name = location_name.split(",")[0].strip() if location_name else "Other"
            loc_attr = f'data-location="{html.escape(country_name)}" data-city="{html.escape(city_name)}"'
            if location_name:
                location_html = f'''
                    <div style="font-size: 13px; color: var(--accent); margin-bottom: 8px; font-weight: bold;">
                        <i class="fa-solid fa-location-dot"></i> {html.escape(location_name)}
                    </div>
                '''
            else:
                location_html = ''

            seo_title = extract_clean_title(caption, location_name)
            meta_desc = build_meta_description(caption)
            formatted_caption = format_caption_html(caption)

            if shortcode not in generated_shortcodes:
                post_url, pub_date = generate_post_page(
                    shortcode, seo_title, meta_desc, location_name,
                    image_urls, formatted_caption, permalink, timestamp,
                    back_url, back_label
                )
                sitemap_entries.append((post_url, pub_date))
                generated_shortcodes.add(shortcode)

            photos_html_block = '<div class="feed-photo-carousel" style="width: 100%; height: 100%; display: flex; overflow-x: auto; scroll-snap-type: x mandatory;">'
            for img_url in image_urls:
                photos_html_block += f"""
                <div class="feed-photo-item" style="flex: 0 0 100%; scroll-snap-align: start; position: relative; min-height: 280px; background-color: #f9f9f9;">
                <img src="{img_url}" alt="{html.escape(seo_title)}" loading="lazy" style="position: absolute; top: 0; left: 0; width: 100%; height: 100%; object-fit: contain;">
                </div>
                """
            photos_html_block += '</div>'

            if len(image_urls) > 1:
                dots_html = '<div class="carousel-dots">' + "".join(
                    f'<span class="carousel-dot{" active" if i == 0 else ""}"></span>'
                    for i in range(len(image_urls))
                ) + '</div>'
            else:
                dots_html = ''

            post_html = f"""
                    <div class="feed-card" {loc_attr}>
                        <div class="feed-photo">
                            {photos_html_block}
                            {dots_html}
                        </div>
                        <div class="feed-content">
                            <div class="feed-header">
                                <h3><a href="posts/{shortcode}.html" style="color: inherit; text-decoration: none;"><span class="en">{html.escape(seo_title)}</span><span class="lang-zh">{html.escape(seo_title)}</span></a></h3>
                            </div>
                            <div class="feed-desc">
                                {location_html}
                                <div class="feed-desc-text">
                                    <p style="margin: 0; text-align: left; font-size: 14px;">{formatted_caption}</p>
                                </div>
                                <button class="read-more-btn" onclick="toggleReadMore(this)">
                                    <span class="en">Show more...</span><span class="lang-zh">顯示更多...</span>
                                </button>
                            </div>
                            <div class="feed-footer" style="margin-top: 15px; gap: 15px;">
                                <img src="Image/Profile.jpeg" alt="Avatar" class="feed-avatar">
                                <a href="posts/{shortcode}.html" style="color: var(--primary); text-decoration: none; font-weight: bold;">
                                    <span class="en">Read Full Post</span><span class="lang-zh">獨立文章頁</span>
                                </a>
                                <span style="color: #ccc;">|</span>
                                <a href="{permalink}" target="_blank" style="color: var(--accent); text-decoration: none; font-weight: bold;">
                                    <span class="en">Instagram</span><span class="lang-zh">在 IG 查看</span>
                                </a>
                            </div>
                        </div>
                    </div>
            """
            cards_html.append(post_html)
            post_count += 1

        if cover_img_id:
            update_home_cover_url(matched_posts, cover_img_id)

        if is_travel_blog:
            loc_groups = {}
            loc_cities = {}
            for p in matched_posts:
                cap = normalize_text(p.get('caption') or '')
                raw_loc = extract_location(cap)
                country = extract_country(raw_loc)
                city = raw_loc.split(",")[0].strip() if raw_loc else "Other"
                loc_groups.setdefault(country, []).append(p)
                loc_cities.setdefault(country, set()).add(city)

            country_cards = []
            sorted_countries = sorted(loc_groups.keys(), key=lambda c: (c == "Other", c))
            for country in sorted_countries:
                sorted_p = sorted(loc_groups[country], key=lambda x: x.get('like_count') or 0, reverse=True)
                cover_img = ""
                for p in sorted_p:
                    img = get_first_image_url(p)
                    if img:
                        cover_img = img
                        break
                if not cover_img:
                    continue

                post_num = len(loc_groups[country])
                cities_str = " · ".join(sorted(loc_cities[country]))
                country_cards.append(f'''
                    <div class="country-card" data-country="{html.escape(country)}" onclick="openCountryBlog(this.dataset.country)">
                        <div class="country-card-img-wrap">
                            <img src="{cover_img}" alt="{html.escape(country)}" loading="lazy">
                        </div>
                        <h3 class="country-card-title">{html.escape(country)}</h3>
                        <p class="country-card-meta">
                            {html.escape(cities_str)}<br>
                            <span class="en">{post_num} stories</span>
                            <span class="lang-zh">共 {post_num} 篇日誌</span>
                        </p>
                        <span class="country-read-btn">READ MORE</span>
                    </div>''')

            generated_html = f'''
            <div class="travel-editorial-wrapper">
                <div id="travel-grid-view">
                    <h2 class="travel-main-title">Welcome to the Blog</h2>
                    <div class="blog-intro-text">
                        <p class="en">To me, travel is more than collecting landscapes—it is an immersive field observation of local culture and environment. I enjoy slowing down in different corners of a city and immersing myself in everyday life to document how locals relate to faith, life and death, animals, and nature. Each entry pairs analog snapshots with on-the-ground field notes, hoping to offer readers a deeper cultural and ecological perspective beyond typical sightseeing. Open to collaborations with travel and culture media, documentary projects, or editorial columns.</p>
                        <p class="lang-zh">對我而言，旅行不只是收集風景，更是一場走進異地文化與環境脈絡的田野觀察。我喜歡在不同的城市角落和當地的日常裡放慢腳步，記錄當地人如何看待信仰、生死、動物與自然環境。每篇日誌都結合了底片隨拍與實地見聞筆記，希望為讀者帶來比打卡更深一層的文化與生態視角。歡迎旅遊文化媒體、人文紀實企劃或故事專欄邀約交流。</p>
                    </div>
                    <div class="travel-country-grid">
                        {"".join(country_cards)}
                    </div>
                </div>
                <div id="travel-posts-view" style="display: none;">
                    <div class="country-view-header">
                        <button class="back-btn-pill" onclick="closeCountryBlog()">
                            <span class="en">← Back</span>
                            <span class="lang-zh">← 上一頁</span>
                        </button>
                        <h2 class="active-country-title" id="active-country-title"></h2>
                        <div class="sort-by-box">
                            <div class="sort-by-label">SORT BY</div>
                            <div class="sort-by-cities" id="sort-by-cities"></div>
                        </div>
                    </div>
                    <div class="feed-list">
                        {"".join(cards_html)}
                    </div>
                </div>
            </div>
            '''
        else:
            generated_html = '\n<div class="feed-list">\n' + "".join(cards_html) + '\n</div>\n'

        print(f"[{', '.join(config['hashtags'])}] 處理完畢，共找到 {post_count} 篇符合的貼文。")

        pattern = rf"({re.escape(start_tag)})(.*?)({re.escape(end_tag)})"
        if re.search(pattern, file_data, flags=re.DOTALL):
            file_data = re.sub(pattern, rf"\1\n{generated_html}\n\3", file_data, flags=re.DOTALL)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(file_data)
            print(f"✅ 已更新 {file_path}")
        else:
            print(f"❌ 錯誤：在 {file_path} 中找不到 {start_tag}")

    # ====== 2. 處理 Gallery 區塊（包含所有 Film Photo + 蜂類與蝴蝶自動擷取中英文學名與屬名） ======
    gal_file = GALLERY_CONFIG["file_path"]
    all_gallery_posts = []
    if os.path.exists(gal_file):
        with open(gal_file, 'r', encoding='utf-8') as f:
            gal_data = f.read()

        gallery_sections_html = ""
        for cat in GALLERY_CONFIG["categories"]:
            cat_title = cat["title"]
            cat_hashtags = [t.lower() for t in cat["hashtags"]]

            cat_posts = [
                p for p in posts
                if any(tag in (p.get('caption') or '').lower() for tag in cat_hashtags)
            ]

            if not cat_posts:
                continue

            all_gallery_posts.extend(cat_posts)
            gallery_sections_html += f'                    <div class="gallery-category" data-category="{html.escape(cat_title)}" style="display: none;">\n'
            gallery_sections_html += f'                        <h3>{cat_title}</h3>\n'
            gallery_sections_html += f'                        <div class="gallery-carousel">\n'

            for post in cat_posts:
                permalink = post.get('permalink', '')
                img_url = get_first_image_url(post)
                if not img_url:
                    continue

                likes = post.get('like_count') or 0
                norm_cap = normalize_text(post.get('caption') or '')
                loc = extract_location(norm_cap)
                short_title = extract_clean_title(norm_cap, loc)[:35]
                alt_text = f"{cat_title} - {short_title}" if short_title else cat_title

                # 為 Bee & Wasp 和 Butterfly 擷取中文俗名 + 拉丁學名/屬名
                taxon_attrs = ""
                if cat_title in ("Bee & Wasp", "Butterfly"):
                    zh_name, latin_name, sp_suffix = extract_taxon_info(norm_cap)
                    if latin_name or sp_suffix:
                        taxon_attrs = (
                            f' data-species="{html.escape(latin_name)}"'
                            f' data-sp-suffix="{html.escape(sp_suffix)}"'
                            f' data-species-zh="{html.escape(zh_name)}"'
                        )

                gallery_sections_html += f'''                            <a href="{permalink}" target="_blank" class="gallery-item" data-likes="{likes}"{taxon_attrs}>
                                <img src="{img_url}" alt="{html.escape(alt_text)}" loading="lazy">
                            </a>\n'''

            gallery_sections_html += '                        </div>\n'
            gallery_sections_html += '                    </div>\n'

        if GALLERY_CONFIG.get("cover_img_id"):
            update_home_cover_url(all_gallery_posts, GALLERY_CONFIG["cover_img_id"])

        pattern_gal = rf'({re.escape(GALLERY_CONFIG["start_tag"])})(.*?)({re.escape(GALLERY_CONFIG["end_tag"])})'
        if re.search(pattern_gal, gal_data, flags=re.DOTALL):
            gal_data = re.sub(pattern_gal, rf'\1\n{gallery_sections_html}\n\3', gal_data, flags=re.DOTALL)
            with open(gal_file, 'w', encoding='utf-8') as f:
                f.write(gal_data)
            print(f"✅ 已更新 {gal_file}")
        else:
            print(f"❌ 錯誤：在 {gal_file} 中找不到 Gallery Start Tag")

    # ====== 3. 更新 sitemap.xml ======
    update_sitemap(sitemap_entries)
    print("🎉 全部 HTML 分頁、獨立文章頁、首頁封面網址與 Sitemap 更新完畢！")

if __name__ == "__main__":
    update_html()
