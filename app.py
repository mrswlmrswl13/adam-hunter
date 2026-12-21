import os
import re
import json
import sqlite3
import urllib.parse
import requests
from bs4 import BeautifulSoup
from flask import Flask, render_template, request, jsonify

base_dir = os.getcwd()
tpl_dir = os.path.join(base_dir, 'templates', 'templates', 'templates')
app = Flask(__name__, template_folder=tpl_dir)
DB_PATH = os.path.join(base_dir, 'hunter_v8.db')

NTFY_TOPIC = "adam_hunter_9988_sa"
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "a1951bf4ea6f5f26b0305d6f53a51a6a16ba45d522233733f87d6d759435850")
SERP_ENDPOINT = "https://serpapi.com" + "/search.json"
NTFY_ENDPOINT = "https://ntfy.sh" + "/" + NTFY_TOPIC

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Mobile Safari/537.36",
    "Accept-Language": "ar-SA,ar;q=0.9,en-US;q=0.8,en;q=0.7"
}

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS tracked_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        url TEXT UNIQUE,
        title TEXT,
        store TEXT,
        current_price REAL
    )''')
    conn.commit()
    conn.close()

init_db()

def get_db():
    return sqlite3.connect(DB_PATH)

def send_ntfy_alert(title, message, url=""):
    headers = {
        "Title": title.encode('utf-8'),
        "Priority": "high",
        "Tags": "rotating_light,moneybag"
    }
    if url:
        headers["Click"] = url
    try:
        requests.post(NTFY_ENDPOINT, data=message.encode('utf-8'), headers=headers, timeout=5)
    except Exception:
        pass

def clean_num(s):
    if not s:
        return ""
    s = str(s)
    for ar, en in zip('٠١٢٣٤٥٦٧٨٩٫,', '0123456789..'):
        s = s.replace(ar, en)
    return s

def resolve_url(raw_text):
    m = re.search(r'(https?://[^\s]+)', raw_text)
    if not m:
        return ""
    url = m.group(1).strip()
    # فك اختصار روابط الجوال مثل amzn.eu أو a.co
    if any(short in url.lower() for short in ['amzn.', 'a.co', 'bit.ly', 'tinyurl', 'salla.sa']):
        try:
            r = requests.head(url, headers=HEADERS, allow_redirects=True, timeout=8)
            if r.url:
                return r.url
        except Exception:
            try:
                r = requests.get(url, headers=HEADERS, allow_redirects=True, timeout=8)
                if r.url:
                    return r.url
            except Exception:
                pass
    return url

def detect_store(url):
    u = url.lower()
    if 'amazon' in u or 'amzn' in u: return 'أمازون'
    if 'noon' in u: return 'نون'
    if 'iherb' in u: return 'آيهيرب'
    if 'aliexpress' in u: return 'علي إكسبريس'
    if 'altawfir' in u: return 'التوفير لاند'
    if 'ninja' in u or 'ananinja' in u: return 'نينجا'
    if 'othaim' in u: return 'العثيم'
    try:
        return urllib.parse.urlparse(url).netloc.replace('www.', '')
    except Exception:
        return 'متجر إلكتروني'

def extract_search_query_from_url(url):
    asin_m = re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})', url, re.I)
    if asin_m:
        return f"amazon.sa {asin_m.group(1)}"
    parsed = urllib.parse.urlparse(url)
    path_parts = [p for p in parsed.path.split('/') if p and len(p) > 2 and p.lower() not in ['dp', 'product', 'p', 'item', 'ar', 'en', 'sa', 'd']]
    if path_parts:
        slug = urllib.parse.unquote(path_parts[0]).replace('-', ' ').replace('_', ' ')
        return f"{slug} {parsed.netloc}"
    return url

def extract_link_info(raw_url):
    url = resolve_url(raw_url)
    store = detect_store(url)
    title = ""
    price = 0.0

    # المحاولة 1: قراءة مباشرة للمتاجر غير المحظورة
    if 'amazon' not in url.lower() and 'noon' not in url.lower():
        try:
            r = requests.get(url, headers=HEADERS, timeout=10, allow_redirects=True)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, 'html.parser')
                og_title = soup.find('meta', property='og:title')
                if og_title and og_title.get('content'):
                    title = og_title['content'].strip()
                for meta_prop in ['product:price:amount', 'og:price:amount']:
                    m = soup.find('meta', property=meta_prop)
                    if m and m.get('content'):
                        val = float(re.sub(r'[^\d.]', '', clean_num(m['content'])))
                        if val > 0:
                            price = val
                            break
        except Exception:
            pass

    # المحاولة 2: استخراج السعر عبر SerpApi من جوجل السعودية
    if price == 0.0 and SERPAPI_KEY:
        query = extract_search_query_from_url(url)
        try:
            params = {
                "engine": "google",
                "q": query,
                "location": "Jeddah, Makkah Province, Saudi Arabia",
                "google_domain": "google.com.sa",
                "gl": "sa",
                "hl": "ar",
                "api_key": SERPAPI_KEY
            }
            res = requests.get(SERP_ENDPOINT, params=params, timeout=15)
            if res.status_code == 200:
                data = res.json()
                # فحص نتائج التسوق أو النتائج العضوية
                all_items = data.get('shopping_results', []) + data.get('inline_shopping_results', []) + data.get('organic_results', [])
                for item in all_items:
                    if not title:
                        title = item.get('title', '').split(':')[0].split('|')[0].strip()
                    if item.get('extracted_price'):
                        price = float(item['extracted_price'])
                        break
                    rich = json.dumps(item, ensure_ascii=False)
                    m = re.search(r'(\d+(?:\.\d{1,2})?)\s*(?:ر\.س|ريال|SAR)', clean_num(rich))
                    if not m:
                        m = re.search(r'(?:ر\.س|ريال|SAR)\s*(\d+(?:\.\d{1,2})?)', clean_num(rich))
                    if m:
                        val = float(m.group(1))
                        if val > 1.0:
                            price = val
                            break
        except Exception:
            pass

    if not title:
        title = f"منتج من {store}"
    return url, title[:85], store, round(price, 2)
def fetch_neighborhood_offers():
    offers = []

    # 1. سحب تخفيضات التوفير لاند مباشرة من متجر سلة
    for path in ["https://altawfirland.com", "https://altawfirland.com"]:
        try:
            r = requests.get(path, headers=HEADERS, timeout=10)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, 'html.parser')
                for el in soup.find_all(['salla-product-card', 'div', 'article']):
                    txt = clean_num(el.get_text(" ", strip=True))
                    if 10 < len(txt) < 150 and ('ريال' in txt or 'ر.س' in txt):
                        m = re.search(r'(.+?)\s+(\d+(?:\.\d{1,2})?)\s*(?:ر\.س|ريال)', txt)
                        if m:
                            name = re.sub(r'(عرضين لكل عميل|طازج اليوم|أضف إلى السلة|تخفيضات|\+)', '', m.group(1)).strip()
                            if 3 < len(name) < 60:
                                line = f"[التوفير لاند] {name} — {m.group(2)} ريال"
                                if line not in offers:
                                    offers.append(line)
                if offers:
                    break
        except Exception:
            continue

    # 2. سحب عروض فرصة ودرب مارت عبر SerpApi بالمسار الصحيح
    if SERPAPI_KEY:
        queries = [
            ('فرصة', '"متاجر فرصة" عروض ريال'),
            ('درب مارت', '"درب مارت" عروض ريال')
        ]
        for store_name, q in queries:
            try:
                params = {
                    "engine": "google",
                    "q": q,
                    "location": "Jeddah, Makkah Province, Saudi Arabia",
                    "google_domain": "google.com.sa",
                    "gl": "sa",
                    "hl": "ar",
                    "num": 10,
                    "api_key": SERPAPI_KEY
                }
                res = requests.get(SERP_ENDPOINT, params=params, timeout=15)
                if res.status_code == 200:
                    data = res.json()
                    for item in data.get('organic_results', []):
                        raw = clean_num(f"{item.get('title', '')} — {item.get('snippet', '')}")
                        clean_text = re.sub(r'(على سناب شات|Snapchat|Spotlight|منصة الأضواء|\.\.\.)', '', raw).strip()
                        if 8 < len(clean_text) < 120:
                            line = f"[{store_name}] {clean_text}"
                            if line not in offers:
                                offers.append(line)
            except Exception:
                continue

    return offers[:40]

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/get_links')
def get_links():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, url, title, store, current_price FROM tracked_links ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()
    items = [{"id": r[0], "url": r[1], "title": r[2], "store": r[3], "price": r[4]} for r in rows]
    return jsonify(items)

@app.route('/add_link', methods=['POST'])
def add_link():
    data = request.json or {}
    raw_input = data.get('url', '').strip()
    if 'http' not in raw_input:
        return jsonify({"status": "error", "message": "يرجى لصق رابط صحيح"})

    clean_url, title, store, price = extract_link_info(raw_input)
    conn = get_db()
    c = conn.cursor()
    try:
        c.execute(
            "INSERT OR REPLACE INTO tracked_links (url, title, store, current_price) VALUES (?, ?, ?, ?)",
            (clean_url, title, store, price)
        )
        conn.commit()
    finally:
        conn.close()

    return jsonify({"status": "success", "title": title, "store": store, "price": price})

@app.route('/delete_link/<int:link_id>', methods=['DELETE'])
def delete_link(link_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM tracked_links WHERE id = ?", (link_id,))
    conn.commit()
    conn.close()
    return jsonify({"status": "success"})

@app.route('/run_radar', methods=['GET', 'POST'])
def run_radar():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, url, title, store, current_price FROM tracked_links")
    rows = c.fetchall()
    hits = 0

    for link_id, url, old_title, old_store, old_price in rows:
        _, new_title, new_store, new_price = extract_link_info(url)
        if new_price > 0:
            c.execute(
                "UPDATE tracked_links SET title = ?, store = ?, current_price = ? WHERE id = ?",
                (new_title, new_store, new_price, link_id)
            )
            if old_price > 0 and new_price < old_price:
                hits += 1
                msg = f"[{new_store}] {new_title}\nالسعر الجديد: {new_price} ريال (كان {old_price} ريال)"
                send_ntfy_alert("انخفاض سعر منتج مراقب", msg, url)

    conn.commit()
    conn.close()
    return jsonify({"status": "ok", "hits": hits, "message": f"تم فحص {len(rows)} رابط — انخفاضات مكتشفة: {hits}"})

@app.route('/neighborhood_offers')
def neighborhood_offers():
    offers = fetch_neighborhood_offers()
    return jsonify({"offers": offers})

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)

