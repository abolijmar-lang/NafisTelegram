
import os
import json
import hmac
import secrets
import requests

from datetime import datetime
from threading import Lock
from flask import Flask, jsonify, request, send_from_directory, session, Response
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET") or secrets.token_hex(32)

BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(BASE, "webapp")
DATA = os.path.join(BASE, "store.json")
UPLOADS = os.path.join(BASE, "uploads")

os.makedirs(UPLOADS, exist_ok=True)

TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN = os.environ.get("ADMIN_ID", "")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

lock = Lock()
MAX_IMAGE_SIZE = 5 * 1024 * 1024
ALLOWED = {"jpg", "jpeg", "png", "webp"}


def load():
    if not os.path.exists(DATA):
        return {"products": [], "orders": []}
    try:
        with open(DATA, encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("products", [])
        data.setdefault("orders", [])
        return data
    except Exception:
        return {"products": [], "orders": []}


def save(data):
    temp = DATA + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, DATA)


def admin_required():
    return session.get("admin") is True


def choices(value):
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


def send_telegram(message):
    if not TOKEN or not ADMIN:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            json={"chat_id": ADMIN, "text": message},
            timeout=15
        )
    except Exception:
        pass


@app.route("/")
def home():
    return send_from_directory(WEB, "index.html")


@app.route("/admin")
def admin_page():
    return send_from_directory(WEB, "admin.html")


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOADS, filename)


@app.route("/api/products")
def products():
    with lock:
        items = load()["products"]

    result = []
    for p in items:
        item = dict(p)
        if item.get("photo"):
            if item["photo"].startswith("local:"):
                item["photo"] = "/uploads/" + item["photo"][6:]
            else:
                item["photo"] = "/api/photo/" + str(p["id"])
        else:
            item["photo"] = ""
        result.append(item)

    return jsonify(result)


@app.route("/api/photo/<int:pid>")
def photo(pid):
    if not TOKEN:
        return "Bot token missing", 503

    with lock:
        p = next(
            (x for x in load()["products"]
             if int(x.get("id", 0)) == pid),
            None
        )

    if not p or not p.get("photo"):
        return "Photo not found", 404

    try:
        r = requests.get(
            f"https://api.telegram.org/bot{TOKEN}/getFile",
            params={"file_id": p["photo"]},
            timeout=20
        ).json()

        if not r.get("ok"):
            return "Photo unavailable", 404

        path = r["result"]["file_path"]
        img = requests.get(
            f"https://api.telegram.org/file/bot{TOKEN}/{path}",
            timeout=30
        )
        img.raise_for_status()

        return Response(
            img.content,
            content_type=img.headers.get("Content-Type", "image/jpeg")
        )
    except Exception:
        return "Photo error", 502


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    if not ADMIN_PASSWORD:
        return jsonify(error="رمز مدیر در Termux تنظیم نشده است."), 503

    data = request.get_json(silent=True) or {}
    password = str(data.get("password", ""))

    if not hmac.compare_digest(password, ADMIN_PASSWORD):
        return jsonify(error="رمز عبور اشتباه است."), 401

    session.clear()
    session["admin"] = True
    return jsonify(ok=True)


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return jsonify(ok=True)


@app.route("/api/admin/products")
def admin_products():
    if not admin_required():
        return jsonify(error="دسترسی غیرمجاز"), 401

    with lock:
        return jsonify(load()["products"])


@app.route("/api/admin/product", methods=["POST"])
def add_product():
    if not admin_required():
        return jsonify(error="دسترسی غیرمجاز"), 401

    name = request.form.get("name", "").strip()
    price = request.form.get("price", "").strip()
    color = request.form.get("color", "").strip()
    size = request.form.get("size", "").strip()
    description = request.form.get("description", "").strip()

    if not name or not price.isdigit() or not color or not size:
        return jsonify(error="اطلاعات محصول کامل یا معتبر نیست."), 400

    image = request.files.get("photo")
    photo_name = ""

    if image and image.filename:
        ext = image.filename.rsplit(".", 1)[-1].lower()

        if ext not in ALLOWED:
            return jsonify(error="فرمت عکس باید JPG، PNG یا WEBP باشد."), 400

        image.seek(0, 2)
        size_bytes = image.tell()
        image.seek(0)

        if size_bytes > MAX_IMAGE_SIZE:
            return jsonify(error="حجم عکس باید کمتر از ۵ مگابایت باشد."), 400

        filename = secrets.token_hex(8) + "." + ext
        image.save(os.path.join(UPLOADS, filename))
        photo_name = "local:" + filename

    with lock:
        data = load()
        pid = max([int(p.get("id", 0)) for p in data["products"]] or [0]) + 1

        data["products"].append({
            "id": pid,
            "name": name,
            "price": price,
            "color": color,
            "size": size,
            "description": description,
            "photo": photo_name
        })
        save(data)

    return jsonify(ok=True, id=pid)


@app.route("/api/admin/product/<int:pid>", methods=["DELETE"])
def delete_product(pid):
    if not admin_required():
        return jsonify(error="دسترسی غیرمجاز"), 401

    with lock:
        data = load()
        product = next(
            (p for p in data["products"] if int(p.get("id", 0)) == pid),
            None
        )

        if not product:
            return jsonify(error="محصول پیدا نشد."), 404

        photo_name = product.get("photo", "")
        data["products"] = [
            p for p in data["products"] if int(p.get("id", 0)) != pid
        ]
        save(data)

    if photo_name.startswith("local:"):
        path = os.path.join(UPLOADS, photo_name[6:])
        if os.path.isfile(path):
            os.remove(path)

    return jsonify(ok=True)


@app.route("/api/admin/orders")
def admin_orders():
    if not admin_required():
        return jsonify(error="دسترسی غیرمجاز"), 401

    with lock:
        return jsonify(load()["orders"])


@app.route("/api/order", methods=["POST"])
def create_order():
    if not TOKEN or not ADMIN:
        return jsonify(error="تنظیمات ربات کامل نیست."), 503

    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    phone = str(data.get("phone", "")).strip()
    items = data.get("items", [])

    if not name or not phone or not isinstance(items, list) or not items:
        return jsonify(error="اطلاعات سفارش ناقص است."), 400

    with lock:
        store = load()
        order_items = []
        total = 0

        for item in items:
            try:
                pid = int(item.get("id", 0))
                qty = int(item.get("qty", 1))
            except Exception:
                return jsonify(error="اطلاعات کالا معتبر نیست."), 400

            if qty < 1 or qty > 20:
                return jsonify(error="تعداد کالا معتبر نیست."), 400

            product = next(
                (p for p in store["products"] if int(p.get("id", 0)) == pid),
                None
            )

            if not product:
                return jsonify(error="یکی از محصولات پیدا نشد."), 400

            color = str(item.get("color", "")).strip()
            size = str(item.get("size", "")).strip()

            if color not in choices(product.get("color")):
                return jsonify(error="رنگ انتخابی معتبر نیست."), 400

            if size not in choices(product.get("size")):
                return jsonify(error="سایز انتخابی معتبر نیست."), 400

            price = int(product["price"])
            subtotal = price * qty
            total += subtotal

            order_items.append({
                "id": pid,
                "name": product["name"],
                "price": price,
                "qty": qty,
                "color": color,
                "size": size,
                "subtotal": subtotal
            })

        order = {
            "id": len(store["orders"]) + 1,
            "name": name,
            "phone": phone,
            "items": order_items,
            "total": total,
            "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": "جدید"
        }

        store["orders"].append(order)
        save(store)

    lines = [
        "🛍 سفارش جدید گالری نفیس",
        "",
        "👤 نام: " + name,
        "📞 تلفن: " + phone,
        ""
    ]

    for item in order_items:
        lines.append(
            f"• {item['name']} | {item['qty']} عدد"
            f" | رنگ: {item['color']} | سایز: {item['size']}"
        )

    lines += [
        "",
        "💰 مبلغ کل: " + f"{total:,}" + " تومان",
        "🧾 شماره سفارش: " + str(order["id"])
    ]

    send_telegram("\n".join(lines))
    return jsonify(ok=True, order_id=order["id"])


if __name__ == "__main__":
    print("NAFIS GALLERY SERVER IS ONLINE")
    app.run(host="127.0.0.1", port=5000, debug=False)

