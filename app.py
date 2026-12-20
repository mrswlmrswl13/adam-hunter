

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
DB_PATH = os.path.join(base_dir, 'hunter_v5.db')

NTFY_TOPIC = "adam_hunter_9988_sa"
SERPER_API_KEY = os.environ.get("SERPER_API_KEY", "b6d62c0c6847d1dae3fba23744cb08191cd8b2e6")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, category_name TEXT, title TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS golden_hunter (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_name TEXT,
        target_price REAL,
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

def clean_num(s):
    if not s:
        return ""
    s = str(s)
    for ar, en in zip('٠١٢٣٤٥٦٧٨٩٫,', '0123456789..'):
        s = s.replace(ar, en)
    return s

def is_brand_match(product_name, title, link=""):
    # استخراج الكلمات النصية من بحث المستخدم (باستثناء الكلمات العامة جداً والأرقام)
    generic_words = {'حليب', 'تونة', 'تونه', 'زيت', 'ارز', 'رز', 'سكر', 'شاي', 'قهوة', 'قهوه', 'ماء', 'مياه', 'دجاج', 'جبن', 'جبنة', 'معجون', 'مجفف', 'بودرة', 'بودره', 'كامل', 'الدسم', 'قليل', 'جم', 'جرام', 'كيلو', 'مل', 'لتر'}
    brand_map = {
        'الخير': ['الخير', 'alkhair', 'al khair', 'al-khair'],
        'انلين': ['انلين', 'أنلين', 'anlene'],
        'المراعي': ['المراعي', 'almarai'],
        'ندى': ['ندى', 'ندا', 'nada'],
        'السعودية': ['السعودية', 'السعوديه', 'saudia'],
        'لونا': ['لونا', 'luna'],
        'نيدو': ['نيدو', 'nido'],
        'نستله': ['نستله', 'nestle'],
        'بوني': ['بوني', 'bonny'],
        'قودي': ['قودي', 'goody'],
        'بوتان': ['بوتان', 'botan'],
        'العافية': ['العافية', 'العافيه', 'afia'],
        'عافية': ['عافية', 'عافيه', 'afia'],
        'نور': ['نور', 'noor'],
        'الأسرة': ['الأسرة', 'الاسرة', 'الاسره', 'alosra'],
        'الوليمة': ['الوليمة', 'الوليمه', 'alwalimah'],
        'أبو كاس': ['كاس', 'abukass', 'abu kass']
    }
    words = [w for w in re.findall(r'[^\d\s]+', product_name.lower()) if w not in generic_words and len(w) > 1]
    if not words:
        return True
    target_text = (str(title) + " " + str(link)).lower()
    for w in words:
        variants = brand_map.get(w, [w])
        if any(v in target_text for v in variants):
            return True
    return False

def hunt_product_price(product_name, ignored_list=None):
    if ignored_list is None:
        ignored_list = []

    headers = {
        'X-API-KEY': SERPER_API_KEY,
        'Content-Type': 'application/json'
    }

    raw_offers = []
    magazines_list = []
    g_search_base = "https://" + "www.google." + "com/search?hl=ar&gl=sa&q="

    def add_offer(title, price, url, store_raw, image_url=""):
        store_clean = normalize_store_name(store_raw, url)
        if not store_clean or price < 2.0:
            return
        if not is_brand_match(product_name, title, url):
            return
        item_sig = f"{store_clean}_{round(price, 2)}_{title[:25]}".strip()
        if item_sig in ignored_list:
            return
        final_url = url if (str(url).startswith('http') and 'google.com' not in str(url)) else g_search_base + urllib.parse.quote(f"{product_name} {store_clean}")
        raw_offers.append({
            'sig': item_sig,
            'title': title[:65],
            'price': round(price, 2),
            'store': store_clean,
            'url': final_url,
            'image': image_url
        })

    # 1. جلب البطاقات من جدة (نفس موقعك الجغرافي في جوجل)
    for endpoint_suffix in ["/search", "/shopping"]:
        try:
            endpoint = "https://" + "google." + "serper.dev" + endpoint_suffix
            payload = {
                "q": product_name,
                "gl": "sa",
                "hl": "ar",
                "location": "Jeddah, Makkah Province, Saudi Arabia",
                "num": 60
            }
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=12)
            if resp.status_code == 200:
                data = resp.json()
                for item in data.get('shopping', []):
                    title = item.get('title', product_name)
                    source = item.get('source', '')
                    img = item.get('imageUrl', '')
                    link = item.get('link') or g_search_base + urllib.parse.quote(f"{product_name} {source}")
                    price_str = clean_num(item.get('price', ''))
                    m = re.search(r'(\d+(?:\.\d{1,2})?)', price_str)
                    if m:
                        add_offer(title, float(m.group(1)), link, source, img)
        except Exception as e:
            print("Search Error:", e)

    unique_offers = []
    seen_sigs = set()
    for off in raw_offers:
        if off['sig'] not in seen_sigs:
            seen_sigs.add(off['sig'])
            unique_offers.append(off)
    top_15_offers = unique_offers[:15]

    # 2. البحث الحصري في مجلات عروض الرفوف للمتاجر الـ 10
    try:
        search_endpoint = "https://" + "google." + "serper.dev" + "/search"
        mag_query = f'{product_name} (عروض OR مجلة OR تخفيضات) (بنده OR العثيم OR كارفور OR الدانوب OR لولو OR التميمي) (site:trweej.com OR site:saudioffers.net OR site:clicflyer.com OR site:d4donline.com OR عروض)'
        payload_mag = {"q": mag_query, "gl": "sa", "hl": "ar", "num": 15, "tbs": "qdr:w"}
        r_mag = requests.post(search_endpoint, headers=headers, json=payload_mag, timeout=12)
        if r_mag.status_code == 200:
            for res in r_mag.json().get('organic', []):
                m_title = res.get('title', '')
                m_snip = clean_num(res.get('snippet', ''))
                m_link = res.get('link', '')
                store_found = normalize_store_name(m_title + " " + m_snip, m_link)
                if store_found and not any(w in m_title for w in ['منتهي', 'انتهى']):
                    price_m = re.search(r'(\d+(?:\.\d{1,2})?)\s*(?:ريال|ر\.س|رس)', m_snip)
                    p_text = f"{price_m.group(1)} ر.س" if price_m else "عرض مجلة"
                    magazines_list.append({
                        'store': store_found,
                        'title': m_title[:60],
                        'price_text': p_text,
                        'url': m_link
                    })
    except Exception as e:
        print("Magazine Error:", e)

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
    c.execute("INSERT INTO golden_hunter (product_name, target_price, current_price, product_url, found_store, offers_json, magazines_json, ignored_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
              (data['name'], float(data['target']), 0, '', 'في وضع التربص...', '[]', '[]', '[]'))
    conn.commit()
    conn.close()
    return jsonify({'status': 'success'})

@app.route('/get_targets')
def get_targets():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id, product_name, target_price, current_price, product_url, found_store, offers_json, magazines_json FROM golden_hunter")
    targets = []
    for r in c.fetchall():
        offers = json.loads(r[6]) if r[6] else []
        mags = json.loads(r[7]) if r[7] else []
        targets.append({
            'id': r[0],
            'name': r[1],
            'target': r[2],
            'current': r[3],
            'url': r[4],
            'store': r[5],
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
    c.execute("SELECT id, product_name, target_price, current_price, ignored_json FROM golden_hunter")
    rows = c.fetchall()
    hits = 0

    for r in rows:
        t_id, p_name, target_p, old_price = r[0], r[1], r[2], r[3]
        ignored_list = json.loads(r[4]) if r[4] else []
        found_price, found_url, found_store, offers_str, mags_str = hunt_product_price(p_name, ignored_list)

        if found_price > 0:
            c.execute("UPDATE golden_hunter SET current_price = ?, product_url = ?, found_store = ?, offers_json = ?, magazines_json = ? WHERE id = ?",
                      (found_price, found_url, found_store, offers_str, mags_str, t_id))

            is_target_hit = (found_price <= target_p)
            is_new_drop = (old_price > 0 and found_price < old_price)

            if is_target_hit or is_new_drop:
                hits += 1
                reason = "وصل للسعر المستهدف!" if is_target_hit else f"انخفض السعر عن السابق ({old_price} ريال)!"
                msg = f"المنتج: {p_name}\nالسعر الأرخص: {found_price} ريال في ({found_store})\nالمستهدف: {target_p} ريال\n{reason}"
                send_ntfy_alert("صيد ثمين جديد! 🎯", msg, found_url)
        else:
            c.execute("UPDATE golden_hunter SET magazines_json = ? WHERE id = ?", (mags_str, t_id))

    conn.commit()
    conn.close()

    if hits > 0:
        return jsonify({'message': f"صيد ثمين! تم رصد {hits} عرض أرخص وإرسال تنبيه لهاتفك."})
    return jsonify({'message': "اكتملت دورة الفحص، وتم تحديث البطاقات ومجلات العروض."})

if __name__ == '__main__':
    app.run(debug=True)
