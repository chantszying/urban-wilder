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

# 多分頁設定 (分別指向 _includes 資料夾內的對應檔案)
FEED_CONFIGS = [
    {
        "file_path": "_includes/TravelBlog.html",
        "hashtag": "#urbanwildertravel",
        "start_tag": "<!-- IG_TRAVEL_POSTS_START -->",
        "end_tag": "<!-- IG_TRAVEL_POSTS_END -->",
        "back_url": "../travel.html",
        "back_label": "返回旅遊日誌",
        "cover_path": "Image/cover_travel.jpg"
    },
    {
        "file_path": "_includes/Project.html",
        "hashtag": "#urbanwilderproject",
        "start_tag": "<!-- IG_PROJECT_POSTS_START -->",
        "end_tag": "<!-- IG_PROJECT_POSTS_END -->",
        "back_url": "../project.html",
        "back_label": "返回小小企劃",
        "cover_path": "Image/cover_project.jpg"
    }
]

# Gallery 類別設定 (指向 _includes/MyGallery.html)
GALLERY_CONFIG = {
    "file_path": "_includes/MyGallery.html",
    "start_tag": "<!-- IG_GALLERY_POSTS_START -->",
    "end_tag": "<!-- IG_GALLERY_POSTS_END -->",
    "cover_path": "Image/cover_gallery.jpg",
    "categories": [
        {"title": "Film Photo", "hashtags": ["#urbanwilderfilm"]},
        {"title": "Cat & Dog", "hashtags": ["#urbanwilderdog", "#urbanwildercat"]},
        {"title": "Bee & Wasp", "hashtags": ["#urbanwilderwasps", "#urbanwilderbees"]},
        {"title": "Butterfly", "hashtags": ["#urbanwilderbutterfly"]}
    ]
}

# 快取已查詢過的地點，避免重複發送請求
COUNTRY_CACHE = {}

def normalize_text(text):
    """將 Unicode 數學粗體/斜體字元轉換為標準英數字，利於 Google 建立索引"""
    if not text:
        return ""
    return unicodedata.normalize("NFKC", text)

def extract_shortcode(permalink, post_id):
    """從 IG 網址擷取短代碼作為獨立網頁檔名 (例如 DcIVh4Djw7l)"""
    match = re.search(r'/(?:p|reel)/([^/]+)/?', permalink or '')
    if match:
        return match.group(1)
    return str(post_id)

def extract_location(caption):
    """擷取 📍 | 後方的地點名稱"""
    location_match = re.search(r'📍\s*\|\s*([^\n\r]+)', caption)
    if location_match:
        return location_match.group(1).split('#')[0].strip()
    return ""

def extract_country(location_name):
    """透過 OpenStreetMap 自動將任意中英文城市／地區轉換為統一的英文國家名"""
    if not location_name:
        return "Other"

    loc_clean = location_name.strip()
    if loc_clean in COUNTRY_CACHE:
        return COUNTRY_CACHE[loc_clean]

    # 修正極少數常見異體字，提高地圖辨識率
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
        time.sleep(1.1)  # 遵守 OpenStreetMap 免費 API 的每秒 1 次請求限制

        if resp.status_code == 200 and resp.json():
            country = resp.json()[0].get("address", {}).get("country")
            if country:
                COUNTRY_CACHE[loc_clean] = country
                return country
    except Exception as e:
        print(f"⚠️ 地點自動辨識失敗 ({loc_clean})：{e}")

    # 若網路異常或查無結果，自動退回用逗號取最後一段（例如 "Tokyo, Japan" -> "Japan"）
    fallback = loc_clean.split(",")[-1].strip() if "," in loc_clean else loc_clean
    COUNTRY_CACHE[loc_clean] = fallback
    return fallback

def extract_clean_title(caption, location_name=""):
    """自動擷取貼文第一句有效文字，並結合地點組成 SEO 標題"""
    lines = [line.strip() for line in caption.splitlines() if line.strip() and line.strip() != '.']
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

def save_top_liked_cover(posts, output_path):
    """從該分類貼文中找出最多 Likes 且有圖片的貼文，下載存成首頁幻燈片封面"""
    valid_posts = [(p, get_first_image_url(p)) for p in posts]
    valid_posts = [(p, url) for p, url in valid_posts if url]
    if not valid_posts:
        print(f"⚠️ {output_path}：找不到可用圖片，略過更新封面。")
        return

    top_post, top_img_url = max(valid_posts, key=lambda item: item[0].get('like_count') or 0)
    likes = top_post.get('like_count') or 0

    try:
        resp = requests.get(top_img_url, timeout=15)
        if resp.status_code == 200:
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            with open(output_path, 'wb') as f:
                f.write(resp.content)
            print(f"🏆 已更新封面 {output_path}（最高讚數：{likes} likes）")
        else:
            print(f"⚠️ 下載封面失敗 {output_path}（HTTP {resp.status_code}）")
    except Exception as e:
        print(f"⚠️ 下載封面發生錯誤 {output_path}：{e}")

def generate_post_page(shortcode, title, description, location_name, image_urls, formatted_caption, permalink, timestamp, back_url, back_label):
    """為單篇貼文生成獨立的 SEO HTML 頁面"""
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
        .post-gallery {{
            display: flex;
            flex-direction: column;
            gap: 18px;
            margin-bottom: 30px;
        }}
        .post-figure {{
            margin: 0;
            background: #f9f9f9;
            border-radius: 6px;
            overflow: hidden;
            text-align: center;
        }}
        .post-figure img {{
            max-width: 100%;
            max-height: 75vh;
            width: auto;
            height: auto;
            display: block;
            margin: 0 auto;
            object-fit: contain;
        }}
        .post-body {{
            font-size: 15.5px;
            color: var(--text);
            word-break: break-word;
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
            <div class="post-gallery">{photos_html}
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

    # ====== 1. 處理 Travel & Project Feed + 生成獨立文章頁 + 更新最高讚數封面 ======
    for config in FEED_CONFIGS:
        file_path = config["file_path"]
        hashtag = config["hashtag"]
        start_tag = config["start_tag"]
        end_tag = config["end_tag"]
        back_url = config["back_url"]
        back_label = config["back_label"]
        cover_path = config.get("cover_path")
        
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
            if hashtag not in raw_caption:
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
            formatted_caption = html.escape(caption).replace('\n', '<br>')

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

            post_html = f"""
                    <div class="feed-card" {loc_attr}>
                        <div class="feed-photo">
                            {photos_html_block}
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

        # 儲存該分類最多 Likes 的照片作為首頁封面
        if cover_path:
            save_top_liked_cover(matched_posts, cover_path)

        # 針對 Travel Blog 生成「Welcome to the Blog 國家目錄」＋「點擊後展開的遊記列表（含右上角 SORT BY 城市）」
        if hashtag == "#urbanwildertravel":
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
            for country in sorted(loc_groups.keys()):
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
                            <span class="lang-zh">共 {post_num} 篇遊記</span>
                        </p>
                        <span class="country-read-btn">READ MORE</span>
                    </div>''')

            generated_html = f'''
            <div class="travel-editorial-wrapper">
                <div id="travel-grid-view">
                    <h2 class="travel-main-title">Welcome to the Blog</h2>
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

        print(f"[{hashtag}] 處理完畢，共找到 {post_count} 篇符合的貼文。")

        pattern = rf"({re.escape(start_tag)})(.*?)({re.escape(end_tag)})"
        if re.search(pattern, file_data, flags=re.DOTALL):
            file_data = re.sub(pattern, rf"\1\n{generated_html}\n\3", file_data, flags=re.DOTALL)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(file_data)
            print(f"✅ 已更新 {file_path}")
        else:
            print(f"❌ 錯誤：在 {file_path} 中找不到 {start_tag}")

    # ====== 2. 處理 Gallery 區塊 + 更新最高讚數封面 ======
    gal_file = GALLERY_CONFIG["file_path"]
    all_gallery_posts = []
    if os.path.exists(gal_file):
        with open(gal_file, 'r', encoding='utf-8') as f:
            gal_data = f.read()

        gallery_html = ""
        for cat in GALLERY_CONFIG["categories"]:
            cat_title = cat["title"]
            cat_hashtags = cat["hashtags"]
            cat_posts = [p for p in posts if any(tag in (p.get('caption') or '') for tag in cat_hashtags)]
            if not cat_posts:
                continue

            all_gallery_posts.extend(cat_posts)
            gallery_html += f'                    <div class="gallery-category">\n'
            gallery_html += f'                        <h3>{cat_title}</h3>\n'
            gallery_html += f'                        <div class="gallery-carousel">\n'

            for post in cat_posts:
                permalink = post.get('permalink', '')
                img_url = get_first_image_url(post)
                if not img_url:
                    continue

                norm_cap = normalize_text(post.get('caption') or '')
                loc = extract_location(norm_cap)
                short_title = extract_clean_title(norm_cap, loc)[:35]
                alt_text = f"{cat_title} - {short_title}" if short_title else cat_title

                gallery_html += f'''                            <a href="{permalink}" target="_blank" class="gallery-item">
                                <img src="{img_url}" alt="{html.escape(alt_text)}" loading="lazy">
                            </a>\n'''

            gallery_html += '                        </div>\n'
            gallery_html += '                    </div>\n'

        # 儲存所有 Gallery 分類中最多 Likes 的照片作為首頁封面
        if GALLERY_CONFIG.get("cover_path"):
            save_top_liked_cover(all_gallery_posts, GALLERY_CONFIG["cover_path"])

        pattern_gal = rf'({re.escape(GALLERY_CONFIG["start_tag"])})(.*?)({re.escape(GALLERY_CONFIG["end_tag"])})'
        if re.search(pattern_gal, gal_data, flags=re.DOTALL):
            gal_data = re.sub(pattern_gal, rf'\1\n{gallery_html}\n\3', gal_data, flags=re.DOTALL)
            with open(gal_file, 'w', encoding='utf-8') as f:
                f.write(gal_data)
            print(f"✅ 已更新 {gal_file}")
        else:
            print(f"❌ 錯誤：在 {gal_file} 中找不到 Gallery Start Tag")

    # ====== 3. 更新 sitemap.xml ======
    update_sitemap(sitemap_entries)
    print("🎉 全部 HTML 分頁、獨立文章頁、首頁封面與 Sitemap 更新完畢！")

if __name__ == "__main__":
    update_html()
