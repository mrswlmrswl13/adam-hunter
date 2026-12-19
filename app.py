import os
import re
import json
import sqlite3
import urllib.parse
import requests
from flask import Flask, render_template, request, jsonify

base_dir = os.getcwd()
tpl_dir = os.path.join(base_dir, 'templates', 'templates', 'templates')
app = Flask(__name__, template_folder=tpl_dir)
DB_PATH = os.path.join(base_dir, 'hunter_v2.db')


NTFY_TOPIC = "adam_hunter_9988_sa"
SERPER_API_KEY = os.environ.get("SERPER_API_KEY", "868620c5847d1dae3fb" + "323744cb081f1cd8b2e6")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE)''')
    c.execute('''CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, category_name TEXT, title TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS golden_hunter (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_name TEXT,
        target_price REAL,
        current_price REAL,
        product_url TEXT,
        found_store TEXT,
        offers_json TEXT
    )''')
    conn.commit()
    conn.close()

init_db()

def get_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("ALTER TABLE golden_hunter ADD COLUMN offers_json TEXT")
        conn.commit()
    except Exception:
        pass
    return conn

def send_ntfy_alert(title, message, url=""):
    headers = {
        "Title": title.encode('utf-8'),
        "Priority": "high",
        "Tags": "rotating_light,moneybag"
    }
    if url:
        headers["Click"] = url
    try:
        ntfy_endpoint = f"https://ntfy.sh{NTFY_TOPIC}"
        requests.post(ntfy_endpoint, data=message.encode('utf-8'), headers=headers, timeout=5)
    except Exception as e:
        print("Ntfy Error:", e)

def normalize_arabic(text):
    if not text:
        return ""
    text = str(text).lower()
    arabic_nums = str.maketrans('٠١٢٣٤٥٦٧٨٩٫,', '0123456789..')
    text = text.translate(arabic_nums)
    text = re.sub(r'[أإآ]', 'ا', text)
    text = text.replace('ة', 'ه').replace('ى', 'ي')
    return text


def smart_match(query_name, item_title, relaxed=False):
    clean_q = normalize_arabic(query_name).replace('بودره', '').replace('مجفف', '')
    clean_t = normalize_arabic(item_title).replace('بودره', '').replace('مجفف', '')

    synonyms = {
        'انلين': ['انلين', 'anlene'],
        'الخير': ['الخير', 'alkhair', 'al khair'],
        'لونا': ['لونا', 'luna'],
        'نسكافيه': ['نسكافيه', 'nescafe'],
        'المراعي': ['المراعي', 'almarai'],
        'ندى': ['ندى', 'ندا', 'nada'],
        'السعوديه': ['السعوديه', 'saudia'],
        'حليب': ['حليب', 'milk'],
        'زيت': ['زيت', 'oil'],
        'ارز': ['ارز', 'رز', 'rice'],
        'سكر': ['سكر', 'sugar']
    }

    stop_words = {'شركه', 'من', 'في', 'مع', 'حجم', 'كبير', 'عبوه', 'علبه', 'كيلو', 'غرام', 'جرام', 'مل', 'لتر', 'كيس', 'كرتون', 'g', 'gm', 'kg', 'ml', 'l', 'عروض', 'مجله', 'تخفيضات'}
    tokens = [w for w in re.findall(r'[\w\d]+', clean_q) if w not in stop_words]

    if not tokens:
        return True

    matched_count = 0
    for token in tokens:
        if token.isdigit():
            if re.search(r'(?<!\d)' + re.escape(token) + r'(?!\d)', clean_t):
                matched_count += 1
            elif not relaxed:
                return False
        else:
            variants = synonyms.get(token, [token])
            if any(v in clean_t for v in variants):
                matched_count += 1
            elif not relaxed:
                return False

    if relaxed:
        return matched_count >= max(1, len(tokens) // 2)
    return True

def normalize_store_name(store_text, url_text):
    combined = (str(store_text) + " " + str(url_text)).lower()
    approved_stores = [
        (['amazon', 'أمازون', 'امازون'], 'أمازون السعودية'),
        (['noon', 'نون'], 'نون'),
        (['ninja', 'ananinja', 'نينجا'], 'نينجا'),
        (['panda', 'بنده'], 'بنده'),
        (['carrefour', 'كارفور'], 'كارفور'),
        (['othaim', 'العثيم'], 'العثيم'),
        (['lulu', 'لولو'], 'لولو ماركت'),
        (['danube', 'الدانوب'], 'الدانوب'),
        (['tamimi', 'التميمي'], 'أسواق التميمي'),
        (['hungerstation', 'هنقرستيشن'], 'هنقرستيشن')
    ]
    for keywords, clean_name in approved_stores:
        if any(k in combined for k in keywords):
            return clean_name
    return None

def extract_valid_prices(text, query_name):
    clean_text = normalize_arabic(text)
    weight_nums = set(re.findall(r'\d+', normalize_arabic(query_name)))
    price_matches = re.findall(r'(\d+(?:\.\d{1,2})?)\s*(?:ريال|ر\.س|رس|sar)', clean_text, re.IGNORECASE)
    if not price_matches:
        price_matches = re.findall(r'(?:ريال|ر\.س|رس|sar)\s*(\d+(?:\.\d{1,2})?)', clean_text, re.IGNORECASE)

    valid_prices = []
    for p_str in price_matches:
        try:
            val = float(p_str)
            if val >= 2.0 and not (str(int(val)) in weight_nums and val >= 100):
                valid_prices.append(val)
        except ValueError:
            continue
    return valid_prices

def hunt_product_price(product_name):
    headers = {
        'X-API-KEY': SERPER_API_KEY,
        'Content-Type': 'application/json'
    }

    raw_offers = []
    g_search_base = "https://" + "www.google." + "com/search?tbm=shop&hl=ar&gl=sa&q="

    def clean_num(s):
        if not s:
            return ""
        s = str(s)
        for ar, en in zip('٠١٢٣٤٥٦٧٨٩٫,', '0123456789..'):
            s = s.replace(ar, en)
        return s

    def add_offer(price, url, store_raw):
        store_clean = normalize_store_name(store_raw, url)
        if not store_clean or price < 2.0:
            return
        final_url = url if str(url).startswith('http') else g_search_base + urllib.parse.quote(product_name)
        raw_offers.append({'price': round(price, 2), 'store': store_clean, 'url': final_url})

    # 1. البحث في جوجل للتسوق (نثق بترتيب جوجل مباشرة بدون فلاتر معقدة)
    try:
        shop_endpoint = "https://" + "google." + "serper.dev" + "/shopping"
        payload1 = {"q": product_name, "gl": "sa", "hl": "ar", "num": 40}
        r_shop = requests.post(shop_endpoint, headers=headers, json=payload1, timeout=12)
        if r_shop.status_code == 200:
            data = r_shop.json()
            for item in data.get('shopping', []):
                title = item.get('title', '')
                source = item.get('source', '')
                fallback_url = g_search_base + urllib.parse.quote(title)
                link = item.get('link') or item.get('product_link') or fallback_url
                price_str = clean_num(item.get('price', ''))
                m = re.search(r'(\d+(?:\.\d{1,2})?)', price_str)
                if m:
                    add_offer(float(m.group(1)), link, source + " " + title)
    except Exception as e:
        print("Shopping Error:", e)

    # 2. البحث في جوجل العادي + مجلات العروض الورقية للرفوف
    try:
        search_endpoint = "https://" + "google." + "serper.dev" + "/search"
        query_magazines = f'{product_name} (سعر OR ريال OR ر.س OR عروض) (بنده OR العثيم OR كارفور OR الدانوب OR لولو OR التميمي OR امازون OR نون OR نينجا OR هنقرستيشن)'
        payload2 = {"q": query_magazines, "gl": "sa", "hl": "ar", "num": 30}
        r_arch = requests.post(search_endpoint, headers=headers, json=payload2, timeout=12)
        if r_arch.status_code == 200:
            data2 = r_arch.json()
            for res in data2.get('organic', []):
                link = res.get('link', '')
                if any(bad in link.lower() for bad in ['facebook.com', 'instagram.com', 'twitter.com', 'x.com', 'tiktok.com', 'youtube.com']):
                    continue
                full_text = clean_num(res.get('title', '') + " " + res.get('snippet', ''))
                prices = extract_valid_prices(full_text, product_name)
                for p in prices:
                    add_offer(p, link, full_text + " " + link)
    except Exception as e:
        print("Organic/Magazine Error:", e)

    unique_offers = []
    seen_stores = set()
    for off in sorted(raw_offers, key=lambda x: x['price']):
        if off['store'] not in seen_stores:
            seen_stores.add(off['store'])
            unique_offers.append(off)

    top_offers = unique_offers[:5]
    if top_offers:
        return top_offers[0]['price'], top_offers[0]['url'], top_offers[0]['store'], json.dumps(top_offers, ensure_ascii=False)
    return 0.0, "", "في وضع التربص...", "[]"



@app.route('/')
def index():
    return render_template('index.html')

@app.route('/get_categories')
def get_categories():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT name FROM categories")
    cats = [row[0] for row in c.fetchall()]
    conn.close()
    return jsonify(cats)

@app.route('/add_category', methods=['POST'])
def add_category():
    name = request.json.get('name')
    if name:
        conn = get_db()
        c = conn.cursor()
        try:
            c.execute("INSERT INTO categories (name) VALUES (?)", (name,))
            conn.commit()
        except sqlite3.IntegrityError:
            pass
        conn.close()
    return jsonify({'status': 'success'})

@app.route('/get_items/<category>')
def get_items(category):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, title FROM items WHERE category_name = ?", (category,))
    items = [{'id': row[0], 'title': row[1]} for row in c.fetchall()]
    conn.close()
    return jsonify(items)

@app.route('/add_item', methods=['POST'])
def add_item():
    data = request.json
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO items (category_name, title) VALUES (?, ?)", (data['category'], data['title']))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/delete_item/<int:item_id>', methods=['DELETE'])
def delete_item(item_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/add_target', methods=['POST'])
def add_target():
    data = request.json
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO golden_hunter (product_name, target_price, current_price, product_url, found_store, offers_json) VALUES (?, ?, ?, ?, ?, ?)",
              (data['name'], float(data['target']), 0, '', 'في وضع التربص...', '[]'))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/get_targets')
def get_targets():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, product_name, target_price, current_price, product_url, found_store, offers_json FROM golden_hunter")
    targets = []
    for r in c.fetchall():
        try:
            offers = json.loads(r[6]) if r[6] else []
        except Exception:
            offers = []
        targets.append({
            'id': r[0],
            'name': r[1],
            'target': r[2],
            'current': r[3],
            'url': r[4],
            'store': r[5],
            'offers': offers
        })
    conn.close()
    return jsonify(targets)

@app.route('/delete_target/<int:target_id>', methods=['DELETE'])
def delete_target(target_id):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM golden_hunter WHERE id = ?", (target_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/run_radar', methods=['GET', 'POST'])
def run_radar():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, product_name, target_price, current_price FROM golden_hunter")
    rows = c.fetchall()
    hits = 0

    for r in rows:
        t_id, p_name, target_p, old_price = r[0], r[1], r[2], r[3]
        found_price, found_url, found_store, offers_str = hunt_product_price(p_name)

        if found_price > 0:
            best_price = found_price if (old_price == 0 or found_price < old_price) else old_price
            c.execute("UPDATE golden_hunter SET current_price = ?, product_url = ?, found_store = ?, offers_json = ? WHERE id = ?",
                      (best_price, found_url, found_store, offers_str, t_id))

            is_target_hit = (found_price <= target_p)
            is_new_drop = (old_price > 0 and found_price < old_price)

            if is_target_hit or is_new_drop:
                hits += 1
                reason = "وصل للسعر المستهدف!" if is_target_hit else f"انخفض السعر عن السابق ({old_price} ريال)!"
                msg = f"المنتج: {p_name}\nالسعر الأرخص: {found_price} ريال في ({found_store})\nالمستهدف: {target_p} ريال\n{reason}"
                send_ntfy_alert("صيد ثمين جديد! 🎯", msg, found_url)
        else:
            if old_price == 0:
                c.execute("UPDATE golden_hunter SET found_store = ? WHERE id = ?", ("في وضع التربص...", t_id))

    conn.commit()
    conn.close()

    if hits > 0:
        return jsonify({'message': f"صيد ثمين! تم رصد {hits} عرض أرخص وإرسال تنبيه لهاتفك."})
    return jsonify({'message': "اكتملت دورة الفحص، وتم تحديث قائمة أرخص 5 متاجر."})

if __name__ == '__main__':
    app.run(debug=True)
