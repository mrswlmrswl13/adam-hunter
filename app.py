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
DB_PATH = os.path.join(base_dir, 'hunter_v12.db')

NTFY_TOPIC = "adam_hunter_9988_sa"
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "a1951bf4ea6f5f26b0305d6f53a51a6a16ba45d522233733f87d6d759435850")
SERP_API_URL = urllib.parse.urljoin("https://serpapi.com", "search.json")
NTFY_API_URL = urllib.parse.urljoin("https://ntfy.sh", NTFY_TOPIC)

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
        requests.post(NTFY_API_URL, data=message.encode('utf-8'), headers=headers, timeout=6)
    except Exception:
        pass

def clean_num(s):
    if not s:
        return ""
    s = str(s)
    for ar, en in zip('٠١٢٣٤٥٦٧٨٩٫,', '0123456789..'):
        s = s.replace(ar, en)
    return s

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

def extract_product_name_from_url(url):
    decoded_url = urllib.parse.unquote(url)
    parsed = urllib.parse.urlparse(decoded_url)
    parts = [p for p in parsed.path.split('/') if p]
    ignore = {'dp', 'gp', 'product', 'p', 'item', 'ar', 'en', 'sa', 'd', 'ref', 's'}
    candidates = []
    for p in parts:
        clean_p = re.sub(r'ref=.*', '', p).strip()
        if clean_p.lower() in ignore:
            continue
        if re.match(r'^[A-Z0-9]{8,12}$', clean_p):
            continue
        words = clean_p.replace('-', ' ').replace('_', ' ').strip()
        if len(words) >= 4:
            candidates.append(words)
    if candidates:
        return max(candidates, key=len)[:80]
    return ""

def extract_link_info(raw_input):
    m_url = re.search(r'(https?://[^\s]+)', raw_input)
    if not m_url:
        return "", "", "متجر", 0.0
    url = m_url.group(1).strip()

    if any(s in url.lower() for s in ['amzn.', 'a.co', 'bit.ly', 'salla.sa']):
        try:
            r = requests.get(url, headers=HEADERS, allow_redirects=True, timeout=8)
            if r.url:
                url = r.url
        except Exception:
            pass

    store = detect_store(url)
    title = extract_product_name_from_url(url)
    price = 0.0

    # المحاولة 1: قراءة الصفحة مباشرة (متاجر مثل نينجا، التوفير لاند، آيهيرب، إلخ)
    if 'amazon' not in url.lower() and 'noon' not in url.lower():
        try:
            r = requests.get(url, headers=HEADERS, timeout=12)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, 'html.parser')
                og_title = soup.find('meta', property='og:title')
                if og_title and og_title.get('content'):
                    title = og_title['content'].strip()
                elif soup.title and soup.title.string:
                    title = soup.title.string.strip()

                # 1أ: وسوم ميتا
                for prop in ['product:price:amount', 'og:price:amount']:
                    m = soup.find('meta', property=prop)
                    if m and m.get('content'):
                        val = float(re.sub(r'[^\d.]', '', clean_num(m['content'])))
                        if val > 0:
                            price = val
                            break

                # 1ب: بيانات JSON الداخلية في الصفحة (مهم لمتجر نينجا وسلة)
                if price == 0.0:
                    json_prices = re.findall(r'"(?:price|sale_price|final_price|amount)"\s*:\s*"?(\d+(?:\.\d{1,2})?)"?', clean_num(r.text))
                    for jp in json_prices:
                        val = float(jp)
                        if 0.5 < val < 10000:
                            price = val
                            break

                # 1ج: البحث في نص الصفحة عن رقم بجانبه رمز الريال الجديد ⃁ أو كلمة ريال/ر.س/SAR
                if price == 0.0:
                    page_txt = clean_num(soup.get_text(" ", strip=True))
                    m_cur = re.search(r'(?:⃁|ر\.س|ريال|SAR)\s*(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*(?:⃁|ر\.س|ريال|SAR)', page_txt)
                    if m_cur:
                        raw_val = m_cur.group(1) or m_cur.group(2)
                        val = float(raw_val)
                        if val > 0.5:
                            price = val
        except Exception:
            pass

    # المحاولة 2: عبر SerpApi (لأمازون ونون أو كبديل)
    if price == 0.0 and SERPAPI_KEY:
        search_q = title.split('|')[0].replace('اشتر', '').strip() if title else url
        try:
            params = {
                "engine": "google_shopping",
                "q": search_q,
                "location": "Jeddah, Makkah Province, Saudi Arabia",
                "google_domain": "google.com.sa",
                "gl": "sa",
                "hl": "ar",
                "api_key": SERPAPI_KEY
            }
            res = requests.get(SERP_API_URL, params=params, timeout=15)
            if res.status_code == 200:
                data = res.json()
                results = data.get('shopping_results', [])
                for item in results:
                    source = str(item.get('source', '')).lower()
                    if store in source or (store == 'أمازون' and 'amazon' in source) or (store == 'نون' and 'noon' in source) or (store == 'نينجا' and 'ninja' in source):
                        if item.get('extracted_price'):
                            price = float(item['extracted_price'])
                            if not title:
                                title = item.get('title', '')
                            break
                if price == 0.0 and results:
                    first = results[0]
                    if first.get('extracted_price'):
                        price = float(first['extracted_price'])
                    if not title:
                        title = first.get('title', '')
        except Exception:
            pass

    if not title:
        title = f"منتج من {store}"
    return url, title[:85], store, round(price, 2)
def fetch_neighborhood_offers():
    offers = []
    tawfir_urls = [
        urllib.parse.urljoin("https://altawfirland.com", "offers"),
        "https://altawfirland.com"
    ]

    for target_url in tawfir_urls:
        try:
            r = requests.get(target_url, headers=HEADERS, timeout=12)
            if r.status_code != 200:
                continue

            json_blocks = re.findall(r'"name"\s*:\s*"([^"]{4,75})"\s*,\s*"[^"]*"\s*:\s*[^,]+,\s*"price"\s*:\s*(\d+(?:\.\d{1,2})?)', r.text)
            for raw_name, raw_price in json_blocks:
                try:
                    name = bytes(raw_name, "utf-8").decode("unicode_escape")
                except Exception:
                    name = raw_name
                name = clean_num(name).strip()
                val = float(raw_price)
                if val > 0 and not any(x in name.lower() for x in ['التوفير لاند', 'سلة', 'شحن', 'توصيل']):
                    line = f"[التوفير لاند] {name} — {val} ريال"
                    if line not in offers:
                        offers.append(line)

            if not offers:
                soup = BeautifulSoup(r.text, 'html.parser')
                for el in soup.find_all(['salla-product-card', 'div', 'article']):
                    txt = clean_num(el.get_text(" ", strip=True))
                    if 8 < len(txt) < 130 and ('ريال' in txt or 'ر.س' in txt or '⃁' in txt):
                        m = re.search(r'(.+?)\s+(\d+(?:\.\d{1,2})?)\s*(?:⃁|ر\.س|ريال)', txt)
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

    return offers[:45]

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
        return jsonify({"status": "error", "message": "يرجى لصق رابط صحيح يبدأ بـ http"})

    clean_url, title, store, price = extract_link_info(raw_input)
    if not clean_url:
        return jsonify({"status": "error", "message": "تعذر التعرف على الرابط"})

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
