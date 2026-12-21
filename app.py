import os
import re
import json
import sqlite3
import urllib.parse
import requests
from bs4 import BeautifulSoup
from flask import Flask, render_template, request, jsonify

base_dir = os.getcwd()
tpl_dir = os.path.join(base_dir, 'templates')
app = Flask(__name__, template_folder=tpl_dir)
DB_PATH = os.path.join(base_dir, 'hunter_v7.db')

NTFY_TOPIC = "adam_hunter_9988_sa"
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "a1951bf4ea6f5f26b0305d6f53a51a6a16ba45d522233733f87d6d759435850")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36",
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
        requests.post(f"https://ntfy.sh{NTFY_TOPIC}", data=message.encode('utf-8'), headers=headers, timeout=5)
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
        domain = urllib.parse.urlparse(url).netloc.replace('www.', '')
        return domain
    except Exception:
        return 'متجر إلكتروني'

def extract_link_info(url):
    store = detect_store(url)
    title = ""
    price = 0.0

    # المحاولة 1: قراءة الصفحة مباشرة
    try:
        r = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, 'html.parser')
            og_title = soup.find('meta', property='og:title')
            if og_title and og_title.get('content'):
                title = og_title['content'].strip()
            elif soup.title and soup.title.string:
                title = soup.title.string.strip()

            # البحث عن السعر في وسوم البيانات المنظمة أو ميتا
            for meta_prop in ['product:price:amount', 'og:price:amount']:
                m = soup.find('meta', property=meta_prop)
                if m and m.get('content'):
                    val = float(re.sub(r'[^\d.]', '', clean_num(m['content'])))
                    if val > 0:
                        price = val
                        break

            if price == 0.0:
                for script in soup.find_all('script', type='application/ld+json'):
                    try:
                        data = json.loads(script.string)
                        text_blob = json.dumps(data)
                        match = re.search(r'"price"\s*:\s*"?(\d+(?:\.\d{1,2})?)"?', text_blob)
                        if match:
                            val = float(match.group(1))
                            if val > 0:
                                price = val
                                break
                    except Exception:
                        continue
    except Exception:
        pass

    # المحاولة 2: إذا حظر المتجر السيرفر، نستخدم SerpApi للبحث عن الرابط الدقيق
    if price == 0.0 and SERPAPI_KEY:
        try:
            params = {
                "engine": "google",
                "q": url,
                "gl": "sa",
                "hl": "ar",
                "api_key": SERPAPI_KEY
            }
            res = requests.get("https://serpapi.com", params=params, timeout=15)
            if res.status_code == 200:
                data = res.json()
                for item in data.get('organic_results', []):
                    if not title:
                        title = item.get('title', '')
                    rich = str(item.get('rich_snippet', '')) + " " + str(item.get('snippet', ''))
                    m = re.search(r'(\d+(?:[.,]\d{1,2})?)\s*(?:ر\.س|ريال|SAR)', clean_num(rich))
                    if m:
                        val = float(m.group(1))
                        if val > 0:
                            price = val
                            break
        except Exception:
            pass

    if not title:
        title = f"منتج من {store}"
    return title[:85], store, round(price, 2)

def fetch_neighborhood_offers():
    offers = []

    # 1. سحب تخفيضات التوفير لاند (منصة سلة)
    for tawfir_url in ["https://altawfirland.com", "https://altawfirland.com"]:
        try:
            r = requests.get(tawfir_url, headers=HEADERS, timeout=10)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, 'html.parser')
                for card in soup.find_all(['salla-product-card', 'div'], class_=re.compile(r'product|item', re.I)):
                    txt = clean_num(card.get_text(" ", strip=True))
                    price_m = re.search(r'(\d+(?:\.\d{1,2})?)\s*(?:ر\.س|ريال|SAR)', txt)
                    if price_m:
                        p_val = price_m.group(1)
                        name_part = txt.split(price_m.group(0))[0]
                        name_part = re.sub(r'(عرضين لكل عميل|طازج اليوم|أضف إلى السلة|\+)', '', name_part).strip()
                        if 3 < len(name_part) < 70:
                            line = f"[التوفير لاند] {name_part} — {p_val} ريال"
                            if line not in offers:
                                offers.append(line)
                if offers:
                    break
        except Exception:
            continue

    # 2. سحب عروض منصة الأضواء (متاجر فرصة + درب مارت) لآخر 3 أيام
    snap_stores = [
        ("فرصة", "https://snapchat.com"),
        ("درب مارت", "https://snapchat.com"),
        ("درب مارت", "https://snapchat.com")
    ]
    for store_name, snap_url in snap_stores:
        try:
            r = requests.get(snap_url, headers=HEADERS, timeout=10)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, 'html.parser')
                next_data = soup.find('script', id='__NEXT_DATA__')
                raw_text = next_data.string if next_data else r.text
                # استخراج عناوين بطاقات الأضواء التي تحتوي على أسعار
                titles = re.findall(r'"title"\s*:\s*"([^"]+)"', raw_text)
                for t in titles:
                    try:
                        decoded = bytes(t, "utf-8").decode("unicode_escape")
                    except Exception:
                        decoded = t
                    cleaned = clean_num(decoded).strip()
                    if re.search(r'\d+(?:\.\d{1,2})?', cleaned) and 4 < len(cleaned) < 85:
                        if not any(x in cleaned.lower() for x in ['snapchat', 'http', 'spotlight', 'متاجر فرصة', 'درب مارت']):
                            line = f"[{store_name}] {cleaned}"
                            if line not in offers:
                                offers.append(line)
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
    url = data.get('url', '').strip()
    if not url or not url.startswith('http'):
        return jsonify({"status": "error", "message": "يرجى إدخال رابط صحيح يبدأ بـ http"})

    title, store, price = extract_link_info(url)
    conn = get_db()
    c = conn.cursor()
    try:
        c.execute(
            "INSERT OR REPLACE INTO tracked_links (url, title, store, current_price) VALUES (?, ?, ?, ?)",
            (url, title, store, price)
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
        new_title, new_store, new_price = extract_link_info(url)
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
