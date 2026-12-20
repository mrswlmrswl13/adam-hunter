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
DB_PATH = os.path.join(base_dir, 'hunter_v6.db')

NTFY_TOPIC = "adam_hunter_9988_sa"
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "a1951b44ee6f5f26b0305d6f53a514af6ba156a4522233733f87d6d759435850")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, category_name TEXT, title TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS golden_hunter (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_name TEXT,
        current_price REAL,
        product_url TEXT,
        found_store TEXT,
        offers_json TEXT,
        magazines_json TEXT,
        ignored_json TEXT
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
        ntfy_endpoint = "https://" + f"ntfy.sh/{NTFY_TOPIC}"
        requests.post(ntfy_endpoint, data=message.encode('utf-8'), headers=headers, timeout=5)
    except Exception as e:
        print("Ntfy Error:", e)

def normalize_store_name(store_text, url_text):
    combined = (str(store_text) + " " + str(url_text)).lower()
    # استبعاد كارفور والدانوب والتميمي نهائياً
    if any(bad in combined for bad in ['carrefour', 'كارفور', 'danube', 'الدانوب', 'tamimi', 'التميمي']):
        return None

    # المتاجر الـ 10 المعتمدة
    approved_stores = [
        (['amazon', 'أمازون', 'امازون'], 'أمازون السعودية'),
        (['noon', 'نون'], 'نون'),
        (['ninja', 'ananinja', 'نينجا'], 'نينجا'),
        (['panda', 'بنده'], 'بنده'),
        (['othaim', 'العثيم'], 'العثيم'),
        (['iherb', 'اي هيرب', 'آي هيرب'], 'آي هيرب'),
        (['trendyol', 'ترينديول', 'ترادينول'], 'ترينديول'),
        (['aliexpress', 'علي اكسبريس', 'علي إكسبريس'], 'علي إكسبريس'),
        (['lulu', 'لولو'], 'لولو ماركت'),
        (['hungerstation', 'هنقرستيشن'], 'هنقرستيشن')
    ]
    for keywords, clean_name in approved_stores:
        if any(k in combined for k in keywords):
            return clean_name
    return None

def clean_num(s):
    if not s:
        return ""
    s = str(s)
    for ar, en in zip('٠١٢٣٤٥٦٧٨٩٫,', '0123456789..'):
        s = s.replace(ar, en)
    return s

def hunt_product_price(product_name, ignored_list=None):
    if ignored_list is None:
        ignored_list = []

    raw_offers = []
    magazines_list = []
    g_search_base = "https://" + "www.google." + "com/search?hl=ar&gl=sa&q="
    serpapi_url = "https://" + "serpapi.com" + "/search.json"

    def add_offer(title, price, url, store_raw, image_url=""):
        store_clean = normalize_store_name(store_raw, url)
        if not store_clean or price < 2.0:
            return
        item_sig = f"{store_clean}_{round(price, 2)}_{title[:25]}".strip()
        if item_sig in ignored_list:
            return
        final_url = url if str(url).startswith('http') else g_search_base + urllib.parse.quote(f"{product_name} {store_clean}")
        raw_offers.append({
            'sig': item_sig,
            'title': title[:65],
            'price': round(price, 2),
            'store': store_clean,
            'url': final_url,
            'image': image_url
        })

    # 1. سحب المنتجات الدعائية (الإعلانات) + بطاقات التسوق من جدة بالترتيب
    try:
        web_params = {
            "engine": "google",
            "q": product_name,
            "location": "Jeddah, Makkah Province, Saudi Arabia",
            "google_domain": "google.com.sa",
            "gl": "sa",
            "hl": "ar",
            "device": "mobile",
            "api_key": SERPAPI_KEY
        }
        r_web = requests.get(serpapi_url, params=web_params, timeout=15)
        if r_web.status_code == 200:
            data = r_web.json()
            ads_and_shop = (
                data.get('inline_shopping_results', []) +
                data.get('shopping_ads', []) +
                data.get('ads', []) +
                data.get('shopping_results', [])
            )
            for item in ads_and_shop:
                title = item.get('title', product_name)
                source = item.get('source') or item.get('displayed_link') or ''
                img = item.get('thumbnail', '')
                link = item.get('link') or g_search_base + urllib.parse.quote(f"{product_name} {source}")
                price_val = item.get('extracted_price')
                if not price_val:
                    m = re.search(r'(\d+(?:\.\d{1,2})?)', clean_num(str(item.get('price', '')) + " " + str(item.get('snippet', ''))))
                    price_val = float(m.group(1)) if m else 0.0
                if price_val > 0:
                    add_offer(title, float(price_val), link, source, img)

            # سحب عروض الرفوف والمجلات والروابط المباشرة للمتاجر الـ 10
            for res in data.get('organic_results', []):
                m_title = res.get('title', '')
                m_snip = clean_num(res.get('snippet', ''))
                m_link = res.get('link', '')
                store_found = normalize_store_name(m_title + " " + m_snip, m_link)

                rich_price = res.get('rich_snippet', {}).get('top', {}).get('detected_extensions', {}).get('price')
                if not rich_price:
                    rich_price = res.get('rich_snippet', {}).get('bottom', {}).get('detected_extensions', {}).get('price')
                if rich_price and store_found:
                    add_offer(m_title, float(rich_price), m_link, store_found, res.get('thumbnail', ''))

                if store_found and not any(w in m_title for w in ['منتهي', 'انتهى']):
                    price_m = re.search(r'(\d+(?:\.\d{1,2})?)\s*(?:ريال|ر\.س|رس)', m_snip)
                    p_text = f"{price_m.group(1)} ر.س" if price_m else "صفحة المتجر / العرض"
                    magazines_list.append({
                        'store': store_found,
                        'title': m_title[:60],
                        'price_text': p_text,
                        'url': m_link
                    })
    except Exception as e:
        print("SerpApi Web Error:", e)

    # 2. إكمال القائمة حتى 15 بطاقة من محرك google_shopping بالترتيب
    if len(raw_offers) < 15:
        try:
            shop_params = {
                "engine": "google_shopping",
                "q": product_name,
                "location": "Jeddah, Makkah Province, Saudi Arabia",
                "google_domain": "google.com.sa",
                "gl": "sa",
                "hl": "ar",
                "api_key": SERPAPI_KEY
            }
            r_shop = requests.get(serpapi_url, params=shop_params, timeout=15)
            if r_shop.status_code == 200:
                for item in r_shop.json().get('shopping_results', []):
                    title = item.get('title', product_name)
                    source = item.get('source', '')
                    img = item.get('thumbnail', '')
                    link = item.get('link') or item.get('product_link') or g_search_base + urllib.parse.quote(f"{product_name} {source}")
                    price_val = item.get('extracted_price')
                    if not price_val:
                        m = re.search(r'(\d+(?:\.\d{1,2})?)', clean_num(item.get('price', '')))
                        price_val = float(m.group(1)) if m else 0.0
                    if price_val > 0:
                        add_offer(title, float(price_val), link, source, img)
        except Exception as e:
            print("SerpApi Shopping Error:", e)

    unique_offers = []
    seen_sigs = set()
    for off in raw_offers:
        if off['sig'] not in seen_sigs:
            seen_sigs.add(off['sig'])
            unique_offers.append(off)
    top_15_offers = unique_offers[:15]
    top_mags = magazines_list[:5]

    if top_15_offers:
        cheapest = min(top_15_offers, key=lambda x: x['price'])
        return cheapest['price'], cheapest['url'], cheapest['store'], json.dumps(top_15_offers, ensure_ascii=False), json.dumps(top_mags, ensure_ascii=False)
    return 0.0, "", "في وضع التربص...", "[]", json.dumps(top_mags, ensure_ascii=False)
@app.route('/')
def index():
    return render_template('index.html')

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
    c.execute("INSERT INTO golden_hunter (product_name, current_price, product_url, found_store, offers_json, magazines_json, ignored_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
              (data['name'], 0, '', 'في وضع التربص...', '[]', '[]', '[]'))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/get_targets')
def get_targets():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, product_name, current_price, product_url, found_store, offers_json, magazines_json FROM golden_hunter")
    targets = []
    for r in c.fetchall():
        offers = json.loads(r[5]) if r[5] else []
        mags = json.loads(r[6]) if r[6] else []
        targets.append({
            'id': r[0],
            'name': r[1],
            'current': r[2],
            'url': r[3],
            'store': r[4],
            'offers': offers,
            'magazines': mags
        })
    conn.close()
    return jsonify(targets)

@app.route('/delete_sub_offer', methods=['POST'])
def delete_sub_offer():
    data = request.json
    t_id = data['target_id']
    sig = data['sig']
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT offers_json, ignored_json FROM golden_hunter WHERE id = ?", (t_id,))
    row = c.fetchone()
    if row:
        offers = json.loads(row[0]) if row[0] else []
        ignored = json.loads(row[1]) if row[1] else []
        new_offers = [o for o in offers if o.get('sig') != sig]
        if sig not in ignored:
            ignored.append(sig)
        if new_offers:
            cheapest = min(new_offers, key=lambda x: x['price'])
            new_best = cheapest['price']
            new_store = cheapest['store']
            new_url = cheapest['url']
        else:
            new_best = 0.0
            new_store = "في وضع التربص..."
            new_url = ""
        c.execute("UPDATE golden_hunter SET offers_json = ?, ignored_json = ?, current_price = ?, found_store = ?, product_url = ? WHERE id = ?",
                  (json.dumps(new_offers, ensure_ascii=False), json.dumps(ignored, ensure_ascii=False), new_best, new_store, new_url, t_id))
        conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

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
    c.execute("SELECT id, product_name, current_price, ignored_json FROM golden_hunter")
    rows = c.fetchall()
    hits = 0

    for r in rows:
        t_id, p_name, old_price = r[0], r[1], r[2]
        ignored_list = json.loads(r[3]) if r[3] else []
        found_price, found_url, found_store, offers_str, mags_str = hunt_product_price(p_name, ignored_list)

        if found_price > 0:
            c.execute("UPDATE golden_hunter SET current_price = ?, product_url = ?, found_store = ?, offers_json = ?, magazines_json = ? WHERE id = ?",
                      (found_price, found_url, found_store, offers_str, mags_str, t_id))

            if old_price > 0 and found_price < old_price:
                hits += 1
                msg = f"المنتج: {p_name}\nالسعر الجديد الأرخص: {found_price} ريال في ({found_store})\nكان سابقاً: {old_price} ريال"
                send_ntfy_alert("انخفاض جديد في السعر! 📉🎯", msg, found_url)
        else:
            c.execute("UPDATE golden_hunter SET magazines_json = ? WHERE id = ?", (mags_str, t_id))

    conn.commit()
    conn.close()

    if hits > 0:
        return jsonify({'message': f"تم رصد {hits} انخفاض جديد في السعر وإرسال تنبيه لهاتفك!"})
    return jsonify({'message': "اكتملت دورة الفحص، وتم تحديث البطاقات ومجلات العروض."})

if __name__ == '__main__':
    app.run(debug=True)
