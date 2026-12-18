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
    return render_template('index.html')
def hunt_product_price(product_name):
    import random
    user_agents = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15',
        'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Mobile Safari/537.36'
    ]
    headers = {
        'User-Agent': random.choice(user_agents),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'ar-SA,ar;q=0.9,en;q=0.8'
    }
    best_price = 0.0
    best_url = ''
    best_store = 'في وضع التربص...'

    # 1. فحص أمازون السعودية
    query = urllib.parse.quote(product_name)
    amazon_base = "https://www." + "amazon.sa"
    amazon_url = amazon_base + "/s?k=" + query
    try:
        res = requests.get(amazon_url, headers=headers, timeout=10)
        if res.status_code == 200:
            cards = re.split(r'data-component-type="s-search-result"', res.text)[1:]
            for card in cards:
                if 'AdHolder' in card[:200] or 'برعاية' in card[:500]:
                    continue
                title_m = re.search(r'<h2[^>]*>(.*?)</h2>', card, re.DOTALL)
                item_title = re.sub(r'<[^>]+>', ' ', title_m.group(1)).strip() if title_m else ''
                if not item_title or not is_product_match(product_name, item_title):
                    continue
                price_m = re.search(r'class="a-price-whole">(\d+)', card)
                asin_m = re.search(r'/dp/([A-Z0-9]{10})', card)
                if price_m:
                    p = float(price_m.group(1).replace(',', ''))
                    if p > 3.0 and (best_price == 0.0 or p < best_price):
                        best_price = p
                        best_url = (amazon_base + "/dp/" + asin_m.group(1)) if asin_m else amazon_url
                        best_store = 'أمازون السعودية'
    except Exception:
        pass

    # 2. الاستمرار في الدوران على باقي المتاجر ومقارنة أسعارها مع أمازون لاختيار الأرخص
        stores_list = [
        ('noon.com', 'نون'),
        ('ananinja.com', 'نينجا'),
        ('panda.sa', 'بنده'),
        ('carrefourksa.com', 'كارفور'),
        ('othaimmarkets.com', 'العثيم'),
        ('luluhypermarket.com', 'لولو ماركت'),
        ('danube.sa', 'الدانوب'),
        ('tamimimarkets.com', 'أسواق التميمي'),
        ('trendyol.com', 'ترينديول'),
        ('aliexpress.com', 'علي إكسبريس')
    ]

    
    ddg_query = urllib.parse.quote(f"{product_name} سعر ريال")
    ddg_domain = "html.duckduckgo" + ".com"
    ddg_url = f"https://{ddg_domain}/html/?q={ddg_query}"
    try:
        res2 = requests.get(ddg_url, headers=headers, timeout=12)
        if res2.status_code == 200:
            results = re.findall(r'<div class="result__body">(.*?)</div>\s*</div>', res2.text, re.DOTALL)
            for block in results:
                clean_text = re.sub(r'<[^>]+>', ' ', block)
                if not is_product_match(product_name, clean_text):
                    continue

                link_m = re.search(r'href="([^"]+)"', block)
                raw_link = link_m.group(1) if link_m else ddg_url
                if 'uddg=' in raw_link:
                    parsed = urllib.parse.parse_qs(urllib.parse.urlparse(raw_link).query)
                    clean_link = parsed.get('uddg', [ddg_url])[0]
                else:
                    clean_link = raw_link

                prices = re.findall(r'(\d+(?:[.,]\d{1,2})?)\s*(?:ريال|ر\.س|SAR)', clean_text, re.IGNORECASE)
                for p_str in prices:
                    p = float(p_str.replace(',', '.'))

                    if p > 3.0 and (best_price == 0.0 or p < best_price):
                        best_price = p
                        best_url = clean_link
                        best_store = 'عروض السعودية'
                        for dom, s_name in stores_list:
                            if dom in clean_link or dom in clean_text or s_name in clean_text:
                                best_store = s_name
                                break
    except Exception:
        pass

    return best_price, best_url, best_store

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/get_categories')
def get_categories():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT name FROM categories")
    cats = [row[0] for row in c.fetchall()]
    conn.close()
    return jsonify(cats)

@app.route('/add_category', methods=['POST'])
def add_category():
    name = request.json.get('name')
    if name:
        conn = sqlite3.connect(DB_PATH)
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
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, title FROM items WHERE category_name = ?", (category,))
    items = [{'id': row[0], 'title': row[1]} for row in c.fetchall()]
    conn.close()
    return jsonify(items)

@app.route('/add_item', methods=['POST'])
def add_item():
    data = request.json
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT INTO items (category_name, title) VALUES (?, ?)", (data['category'], data['title']))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/delete_item/<int:item_id>', methods=['DELETE'])
def delete_item(item_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/add_target', methods=['POST'])
def add_target():
    data = request.json
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("INSERT INTO golden_hunter (product_name, target_price, current_price, product_url, found_store) VALUES (?, ?, ?, ?, ?)",
              (data['name'], data['target'], 0, '', 'في انتظار الفحص'))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/get_targets')
def get_targets():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, product_name, target_price, current_price, product_url, found_store FROM golden_hunter")
    targets = [{'id': r[0], 'name': r[1], 'target': r[2], 'current': r[3], 'url': r[4], 'store': r[5]} for r in c.fetchall()]
    conn.close()
    return jsonify(targets)

@app.route('/delete_target/<int:target_id>', methods=['DELETE'])
def delete_target(target_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM golden_hunter WHERE id = ?", (target_id,))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/run_radar')
def run_radar():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, product_name, target_price, current_price FROM golden_hunter")
    rows = c.fetchall()
    hits = 0

    for r in rows:
        t_id, p_name, target_p, old_price = r[0], r[1], r[2], r[3]
        found_price, found_url, found_store = hunt_product_price(p_name)
        
        # إذا وجد سعراً أقل من السعر المسجل سابقاً أو كان أول رصد، يقوم بتحديث البطاقة وإرسال تنبيه
        if found_price > 0 and (old_price == 0 or found_price < old_price):
            c.execute("UPDATE golden_hunter SET current_price = ?, product_url = ?, found_store = ? WHERE id = ?",
                      (found_price, found_url, found_store, t_id))
            if found_price <= target_p:
                hits += 1
                msg = f"المنتج: {p_name}\nالسعر الجديد الأقل: {found_price} ريال (المستهدف: {target_p})\nالمتجر: {found_store}"
                send_ntfy_alert("صيد ذهبي جديد! 🎯", msg, found_url)
        elif old_price == 0:
            c.execute("UPDATE golden_hunter SET found_store = ? WHERE id = ?", (found_store, t_id))

    conn.commit()
    conn.close()

    if hits > 0:
        return jsonify({'message': 'صيد ذهبي! تم رصد (' + str(hits) + ') عرض أقل من السابق!'})

    return jsonify({'message': 'اكتملت الدورة! الرادار يتربص لأي هبوط جديد في الأسعار.'})

if __name__ == '__main__':
    app.run(debug=True)
