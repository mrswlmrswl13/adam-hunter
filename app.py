from flask import Flask, render_template, request, jsonify
import sqlite3
import os
import re
import requests
import urllib.parse

base_dir = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, template_folder=os.path.join(base_dir, 'templates', 'templates', 'templates'))
DB_PATH = os.path.join(base_dir, 'hunter_v2.db')

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('CREATE TABLE IF NOT EXISTS categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE)')
    c.execute('CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, category_name TEXT, title TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS golden_hunter (id INTEGER PRIMARY KEY AUTOINCREMENT, product_name TEXT, target_price REAL, current_price REAL, product_url TEXT, found_store TEXT)')
    conn.commit()
    conn.close()

init_db()

def send_ntfy_alert(title, message, url=""):
    topic = "adam_hunter_9988_sa"
    headers = {"Title": title.encode('utf-8')}
    if url:
        headers["Click"] = url
    try:
        ntfy_endpoint = "https://" + "ntfy.sh/" + topic
        requests.post(ntfy_endpoint, data=message.encode('utf-8'), headers=headers, timeout=5)
    except Exception as e:
        print("Ntfy Error:", e)

def normalize_arabic(text):
    text = text.lower()
    text = re.sub(r'[أإآ]', 'ا', text)
    text = re.sub(r'ة', 'ه', text)
    text = re.sub(r'ى', 'ي', text)
    return text

def is_product_match(query_name, item_title):
    clean_q = normalize_arabic(query_name)
    clean_t = normalize_arabic(item_title)
    
    stop_words = {'شركه', 'من', 'في', 'جم', 'جرام', 'غ', 'مل', 'لتر', 'كجم', 'كيلو', 'علبه', 'كيس', 'عبوه'}
    tokens = [w for w in re.findall(r'[\w\d]+', clean_q) if w not in stop_words]
    
    if not tokens:
        return True
        
    for token in tokens:
        if token.isdigit():
            if not re.search(r'(?<!\d)' + re.escape(token) + r'(?!\d)', clean_t):
                return False
        else:
            if token not in clean_t:
                return False
    return True
    
def get_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("ALTER TABLE golden_hunter ADD COLUMN offers_json TEXT")
        conn.commit()
    except Exception:
        pass
    return conn

def smart_match(query_name, item_title):
    clean_q = normalize_arabic(query_name).replace('بودره', 'مجفف')
    clean_t = normalize_arabic(item_title).replace('بودره', 'مجفف')
    
    # قاموس المرادفات الإنجليزية والعربية للشركات والمنتجات
    synonyms = {
        'انلين': ['انلين', 'anlene'],
        'الخير': ['الخير', 'alkhair', 'al khair'],
        'لونا': ['لونا', 'luna'],
        'نسكافيه': ['نسكافيه', 'nescafe'],
        'حليب': ['حليب', 'milk'],
        'مجفف': ['مجفف', 'powder', 'dry']
    }
    
    stop_words = {'شركه', 'من', 'في', 'جم', 'جرام', 'غ', 'مل', 'لتر', 'كجم', 'كيلو', 'علبه', 'كيس', 'عبوه', 'g', 'gm', 'kg', 'ml'}
    tokens = [w for w in re.findall(r'[\w\d]+', clean_q) if w not in stop_words]
    
    for token in tokens:
        if token.isdigit():
            # يطابق الرقم حتى لو التصق بحرف مثل 400g أو 400جم، ولا يطابق 1400
            if not re.search(r'(?<!\d)' + re.escape(token) + r'(?!\d)', clean_t):
                return False
        else:
            variants = synonyms.get(token, [token])
            if not any(v in clean_t for v in variants):
                return False
    return True

def match_approved_store(store_text, url_text):
    combined = (str(store_text) + " " + str(url_text)).lower()
    if 'amazon' in combined or 'أمازون' in combined:
        return None
    approved = [
        (['noon', 'نون'], 'نون'),
        (['ninja', 'ananinja', 'نينجا'], 'نينجا'),
        (['panda', 'بنده'], 'بنده'),
        (['carrefour', 'كارفور'], 'كارفور'),
        (['othaim', 'العثيم'], 'العثيم'),
        (['lulu', 'لولو'], 'لولو ماركت'),
        (['danube', 'الدانوب'], 'الدانوب'),
        (['tamimi', 'التميمي'], 'أسواق التميمي'),
        (['trendyol', 'ترينديول'], 'ترينديول'),
        (['aliexpress', 'علي إكسبريس'], 'علي إكسبريس'),
        (['tawfer', 'توفر'], 'مجلة توفر'),
        (['d4d', 'مجلة', 'عروض'], 'مجلة عروض')
    ]
    for keywords, clean_name in approved:
        if any(k in combined for k in keywords):
            return clean_name
    return None

def hunt_product_price(product_name):
    import json
    p1 = "b6d62c0c6847d1dae3fb"
    p2 = "a23744cb08191cd8b2e6"
    headers = {
        'X-API-KEY': p1 + p2,
        'Content-Type': 'application/json'
    }
    raw_offers = []
    g_search_base = "https://www.google." + "com/search?tbm=shop&hl=ar&gl=SA&q="

    def add_offer(price, url, store_raw):
        store_clean = match_approved_store(store_raw, url)
        if not store_clean or price <= 3.0:
            return
        if url and str(url).startswith('http'):
            final_url = url
        else:
            final_url = g_search_base + urllib.parse.quote(product_name)
        raw_offers.append({'price': price, 'store': store_clean, 'url': final_url})

    # 1. البحث في بطاقات جوجل للتسوق (Google Shopping SA)
    try:
        shop_endpoint = "https://google.serper." + "dev/shopping"
        payload = {"q": product_name, "gl": "sa", "hl": "ar", "num": 40}
        r_shop = requests.post(shop_endpoint, headers=headers, json=payload, timeout=12)
        if r_shop.status_code == 200:
            for item in r_shop.json().get('shopping', []):
                title = item.get('title', '')
                source = item.get('source', '')
                fallback_url = g_search_base + urllib.parse.quote(title)
                link = item.get('link') or item.get('product_link') or fallback_url
                price_str = str(item.get('price', ''))
                if smart_match(product_name, title):
                    m = re.search(r'(\d+(?:[.,]\d{1,2})?)', price_str)
                    if m:
                        add_offer(float(m.group(1).replace(',', '.')), link, source)
    except Exception:
        pass

    # 2. البحث المكمل في نتائج جوجل ومجلات العروض (آخر أسبوع فقط)
    try:
        search_endpoint = "https://google.serper." + "dev/search"
        payload2 = {"q": f"{product_name} سعر ريال", "gl": "sa", "hl": "ar", "num": 25, "tbs": "qdr:w"}
        r_srch = requests.post(search_endpoint, headers=headers, json=payload2, timeout=12)
        if r_srch.status_code == 200:
            for res in r_srch.json().get('organic', []):
                link = res.get('link', '')
                if any(bad in link.lower() for bad in ['facebook.com', 'instagram.com', 'twitter.com', 'x.com', 'tiktok.com']):
                    continue
                full_txt = res.get('title', '') + ' ' + res.get('snippet', '')
                if smart_match(product_name, full_txt):
                    prices = re.findall(r'(\d+(?:[.,]\d{1,2})?)\s*(?:ريال|ر\.س|SAR)', full_txt, re.IGNORECASE)
                    for p_str in prices:
                        add_offer(float(p_str.replace(',', '.')), link, full_txt + " " + link)
    except Exception:
        pass

    # ترتيب العروض المتاحة من الأرخص إلى الأغلى وعرض المتوفر (بحد أقصى 6 عروض)
    unique_offers = []
    seen = set()
    for off in sorted(raw_offers, key=lambda x: x['price']):
        key = (off['store'], round(off['price'], 2))
        if key not in seen:
            seen.add(key)
            unique_offers.append(off)

    top_offers = unique_offers[:6]
    if top_offers:
        return top_offers[0]['price'], top_offers[0]['url'], top_offers[0]['store'], json.dumps(top_offers, ensure_ascii=False)
    return 0.0, '', 'في وضع التربص...', '[]'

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
              (data['name'], data['target'], 0, '', 'في انتظار الفحص', '[]'))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/get_targets')
def get_targets():
    import json
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, product_name, target_price, current_price, product_url, found_store, offers_json FROM golden_hunter")
    targets = []
    for r in c.fetchall():
        try:
            offers = json.loads(r[6]) if r[6] else []
        except Exception:
            offers = []
        targets.append({'id': r[0], 'name': r[1], 'target': r[2], 'current': r[3], 'url': r[4], 'store': r[5], 'offers': offers})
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

@app.route('/run_radar')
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
            if old_price == 0 or found_price < old_price:
                c.execute("UPDATE golden_hunter SET current_price = ?, product_url = ?, found_store = ?, offers_json = ? WHERE id = ?",
                          (found_price, found_url, found_store, offers_str, t_id))
                if found_price <= target_p:
                    hits += 1
                    msg = f"المنتج: {p_name}\nالسعر الأرخص: {found_price} ريال (المستهدف: {target_p})\nالمتجر: {found_store}"
                    send_ntfy_alert("صيد ذهبي جديد! 🎯", msg, found_url)
            else:
                c.execute("UPDATE golden_hunter SET offers_json = ? WHERE id = ?", (offers_str, t_id))
        elif old_price == 0:
            c.execute("UPDATE golden_hunter SET found_store = ? WHERE id = ?", (found_store, t_id))

    conn.commit()
    conn.close()

    if hits > 0:
        return jsonify({'message': 'صيد ذهبي! تم رصد (' + str(hits) + ') عرض أرخص من السابق!'})

    return jsonify({'message': 'اكتملت الدورة وتم تحديث العروض المتاحة (حتى 6 متاجر)!'})

if __name__ == '__main__':
    app.run(debug=True)

                
