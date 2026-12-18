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
        pass

def hunt_product_price(product_name):
    import random
    user_agents = [
        'Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36',
        'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1'
    ]
    headers = {
        'User-Agent': random.choice(user_agents),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'ar-SA,ar;q=0.9,en-US;q=0.8,en;q=0.7'
    }
    best_price = 0.0
    best_url = ''
    best_store = 'في وضع التربص...'
    query = urllib.parse.quote(product_name)

    def check_and_update(price, url, store_name):
        nonlocal best_price, best_url, best_store
        if price > 3.0 and (best_price == 0.0 or price < best_price):
            best_price = price
            best_url = url
            best_store = store_name

    # 1. محرك جوجل للتسوق (Google Shopping - نون، نينجا، كارفور، المتاجر المحلية)
    try:
        g_host = "www.google." + "com"
        g_shop_url = f"https://{g_host}/search?q={query}&tbm=shop&hl=ar&gl=SA"
        r_g = requests.get(g_shop_url, headers=headers, timeout=10)
        if r_g.status_code == 200:
            # تقسيم بطاقات المنتجات في جوجل للتسوق
            blocks = re.split(r'class="[^"]*(?:sh-dgr__content|sh-dlr__list-result|i0X6df|KZmu8e)[^"]*"', r_g.text)[1:]
            if not blocks:
                blocks = re.findall(r'<div[^>]*>(.*?)</div>', r_g.text, re.DOTALL)
            
            stores_map = {
                'noon': 'نون', 'نون': 'نون',
                'ninja': 'نينجا', 'نينجا': 'نينجا',
                'panda': 'بنده', 'بنده': 'بنده',
                'carrefour': 'كارفور', 'كارفور': 'كارفور',
                'othaim': 'العثيم', 'العثيم': 'العثيم',
                'lulu': 'لولو ماركت', 'لولو': 'لولو ماركت',
                'danube': 'الدانوب', 'الدانوب': 'الدانوب',
                'tamimi': 'التميمي', 'التميمي': 'التميمي',
                'nahdi': 'النهدي', 'النهدي': 'النهدي',
                'trendyol': 'ترينديول', 'ترينديول': 'ترينديول',
                'aliexpress': 'علي إكسبريس'
            }

            for blk in blocks[:25]:
                clean_txt = re.sub(r'<[^>]+>', ' ', blk[:2500])
                if is_product_match(product_name, clean_txt):
                    prices = re.findall(r'(\d+(?:[.,]\d{1,2})?)\s*(?:ريال|ر\.س|SAR)', clean_txt, re.IGNORECASE)
                    if prices:
                        detected = 'عروض جوجل'
                        for k, v in stores_map.items():
                            if k in clean_txt.lower():
                                detected = v
                                break
                        for p_str in prices:
                            check_and_update(float(p_str.replace(',', '.')), g_shop_url, detected)
    except Exception:
        pass

    # 2. منصات مجلات العروض الأسبوعية للسوبرماركت (توفر Tawfer و D4D)
    flyer_sources = [
        ('مجلة توفر', "https://" + "tawfer." + "sa/search?q=" + query),
        ('مجلة D4D', "https://" + "d4donline." + "com/ar/saudi-arabia/search?q=" + query)
    ]

    for flyer_label, flyer_url in flyer_sources:
        try:
            r_fl = requests.get(flyer_url, headers=headers, timeout=8)
            if r_fl.status_code == 200:
                blocks = re.split(r'<(?:div|article|li)[^>]*class="[^"]*(?:product|item|offer|card)[^"]*"', r_fl.text)[1:]
                for blk in blocks[:15]:
                    clean_blk = re.sub(r'<[^>]+>', ' ', blk[:2000])
                    if is_product_match(product_name, clean_blk):
                        prices = re.findall(r'(\d+(?:[.,]\d{1,2})?)\s*(?:ريال|ر\.س|SAR)', clean_blk, re.IGNORECASE)
                        store_detected = flyer_label
                        for s_name in ['بنده', 'العثيم', 'الدانوب', 'لولو', 'كارفور', 'التميمي', 'مانويل', 'الراية']:
                            if s_name in clean_blk:
                                store_detected = f"عروض {s_name}"
                                break
                        for p_str in prices:
                            check_and_update(float(p_str.replace(',', '.')), flyer_url, store_detected)
        except Exception:
            continue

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
        
        if found_price > 0 and (old_price == 0 or found_price < old_price):
            c.execute("UPDATE golden_hunter SET current_price = ?, product_url = ?, found_store = ? WHERE id = ?",
                      (found_price, found_url, found_store, t_id))
            if found_price <= target_p:
                hits += 1
                msg = f"المنتج: {p_name}\nالسعر الأرخص: {found_price} ريال (المستهدف: {target_p})\nالمتجر: {found_store}"
                send_ntfy_alert("صيد ذهبي جديد! 🎯", msg, found_url)
        elif old_price == 0:
            c.execute("UPDATE golden_hunter SET found_store = ? WHERE id = ?", (found_store, t_id))

    conn.commit()
    conn.close()

    if hits > 0:
        return jsonify({'message': 'صيد ذهبي! تم رصد (' + str(hits) + ') عرض أرخص من السابق!'})

    return jsonify({'message': 'اكتملت الدورة على جوجل للتسوق والمجلات الأسبوعية!'})

if __name__ == '__main__':
    app.run(debug=True)
                
