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
        requests.post("https://ntfy.sh" + topic, data=message.encode('utf-8'), headers=headers, timeout=5)
    except Exception as e:
        print("Ntfy Error:", e)

def hunt_product_price(product_name):
    headers = {'User-Agent': 'Mozilla/5.0'}
    best_price = 0.0
    best_url = ''
    best_store = 'في وضع التربص...'

    stores = {
        'بنده': 'panda.sa',
        'كارفور': 'carrefourksa.com',
        'العثيم': 'othaimmarkets.com',
        'أمازون': 'amazon.sa',
        'ترينديول': 'trendyol.com',
        'لولو': 'luluhypermarket.com',
        'علي إكسبريس': 'aliexpress.com'
    }

    query = urllib.parse.quote(f'{product_name} سعر ريال')
    rss_url = "https://google.com" + query + "&hl=ar&gl=SA&ceid=SA:ar"

    try:
        res = requests.get(rss_url, headers=headers, timeout=12)
        if res.status_code == 200:
            items = re.findall(r'<item>(.*?)</item>', res.text, re.DOTALL)
            for item in items[:15]:
                title_m = re.search(r'<title>(.*?)</title>', item)
                link_m = re.search(r'<link>(.*?)</link>', item)
                title = title_m.group(1) if title_m else ''
                link = link_m.group(1) if link_m else ''

                prices = re.findall(r'(\d+(?:\.\d{1,2})?)\s*(?:ريال|ر\.س|SAR)', title, re.IGNORECASE)
                for p_str in prices:
                    p = float(p_str)
                    if p > 1.0 and (best_price == 0.0 or p < best_price):
                        best_price = p
                        best_url = link
                        best_store = 'عروض السعودية'
                        for s_name, s_dom in stores.items():
                            if s_dom in title or s_name in title:
                                best_store = s_name
                                break
        else:
            best_store = f'رمز الاستجابة {res.status_code}'
    except Exception as e:
        best_store = 'تعذر الاتصال'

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
    c.execute("SELECT id, product_name, target_price FROM golden_hunter")
    rows = c.fetchall()
    hits = 0

    for r in rows:
        t_id, p_name, target_p = r[0], r[1], r[2]
        found_price, found_url, found_store = hunt_product_price(p_name)
        c.execute("UPDATE golden_hunter SET current_price = ?, product_url = ?, found_store = ? WHERE id = ?",
                  (found_price, found_url, found_store, t_id))
        if found_price > 0 and found_price <= target_p:
            hits += 1
            msg = f"المنتج: {p_name}\nالسعر: {found_price} ريال (المستهدف: {target_p})\nالمتجر: {found_store}"
            send_ntfy_alert("صيد ذهبي جديد! 🎯", msg, found_url)

    conn.commit()
    conn.close()

    if hits > 0:
        return jsonify({'message': 'صيد ذهبي! الرادار وجد (' + str(hits) + ') عرض يطابق سعرك الذهبي!'})

    send_ntfy_alert("تقرير الصياد الذهبي", "اكتمل الفحص بنجاح، لا توجد أسعار ذهبية حالياً.")
    return jsonify({'message': 'اكتمل الفحص! تم تحديث الأسعار المرصودة في البطاقات.'})

if __name__ == '__main__':
    app.run(debug=True)
