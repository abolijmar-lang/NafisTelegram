
import os
import json
import time
import requests
from datetime import datetime
from threading import Lock

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE, "store.json")
UPLOADS = os.path.join(BASE, "uploads")

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = os.getenv("ADMIN_ID", "0")

if not TOKEN:
    raise SystemExit("BOT_TOKEN تنظیم نشده است.")

API = f"https://api.telegram.org/bot{TOKEN}/"
file_lock = Lock()

carts = {}
pending = {}
checkout = {}

def load_data():
    with file_lock:
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            data = {"products": [], "orders": []}

    data.setdefault("products", [])
    data.setdefault("orders", [])
    return data

def save_data(data):
    with file_lock:
        temp = DATA_FILE + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(temp, DATA_FILE)

def api(method, data=None, files=None):
    try:
        response = requests.post(
            API + method,
            data=data,
            files=files,
            timeout=40
        )
        return response.json()
    except Exception as e:
        print("Telegram error:", e)
        return {}

def send(chat_id, text, keyboard=None):
    payload = {"chat_id": chat_id, "text": text}
    if keyboard:
        payload["reply_markup"] = json.dumps(
            keyboard, ensure_ascii=False
        )
    return api("sendMessage", payload)

def answer_callback(callback_id, text=""):
    api("answerCallbackQuery", {
        "callback_query_id": callback_id,
        "text": text
    })

def main_menu(chat_id):
    rows = [
        [{"text": "🛍 مشاهده محصولات"}],
        [{"text": "🛒 سبد خرید"}],
        [{"text": "❌ لغو عملیات"}]
    ]

    if str(chat_id) == str(ADMIN_ID):
        rows.append([{"text": "📦 سفارش‌های مشتریان"}])

    return {"keyboard": rows, "resize_keyboard": True}

def choices(value):
    if isinstance(value, list):
        result = [str(x).strip() for x in value if str(x).strip()]
    else:
        result = [
            x.strip() for x in str(value or "").split(",")
            if x.strip()
        ]
    return result or ["ندارد"]

def find_product(pid):
    data = load_data()
    for product in data["products"]:
        if int(product.get("id", -1)) == pid:
            return product
    return None

def send_product(chat_id, product):
    pid = int(product["id"])
    colors = choices(product.get("color"))
    sizes = choices(product.get("size"))

    pending[chat_id] = {
        "pid": pid,
        "color": None,
        "size": None,
        "qty": 1
    }

    keyboard = []

    for i, color in enumerate(colors[:8]):
        keyboard.append([{
            "text": "🎨 " + color,
            "callback_data": f"c:{pid}:{i}"
        }])

    for i, size in enumerate(sizes[:8]):
        keyboard.append([{
            "text": "📏 " + size,
            "callback_data": f"s:{pid}:{i}"
        }])

    keyboard.append([
        {"text": "➖", "callback_data": f"q-:{pid}"},
        {"text": "تعداد: ۱", "callback_data": "noop"},
        {"text": "➕", "callback_data": f"q+:{pid}"}
    ])

    keyboard.append([{
        "text": "🛒 افزودن به سبد خرید",
        "callback_data": f"add:{pid}"
    }])

    caption = (
        f"🌷 {product.get('name', 'محصول')}\n"
        f"💰 قیمت: {product.get('price', 'تماس بگیرید')}\n"
        f"🎨 رنگ‌های موجود: {', '.join(colors)}\n"
        f"📏 سایزهای موجود: {', '.join(sizes)}\n"
        f"📝 {product.get('description', '')}\n\n"
        "ابتدا رنگ و سایز را انتخاب کن."
    )

    photo = str(product.get("photo", ""))

    if photo.startswith("local:"):
        filename = os.path.basename(photo[6:])
        path = os.path.join(UPLOADS, filename)

        if os.path.isfile(path):
            with open(path, "rb") as image_file:
                api("sendPhoto", {
                    "chat_id": chat_id,
                    "caption": caption[:1000],
                    "reply_markup": json.dumps(
                        {"inline_keyboard": keyboard},
                        ensure_ascii=False
                    )
                }, {"photo": image_file})
            return

    elif photo:
        result = api("sendPhoto", {
            "chat_id": chat_id,
            "photo": photo,
            "caption": caption[:1000],
            "reply_markup": json.dumps(
                {"inline_keyboard": keyboard},
                ensure_ascii=False
            )
        })
        if result.get("ok"):
            return

    send(chat_id, caption, {
        "inline_keyboard": keyboard
    })

def show_products(chat_id):
    data = load_data()
    products = data["products"]

    if not products:
        send(chat_id, "فعلاً محصولی ثبت نشده است.")
        return

    buttons = []

    for p in products:
        buttons.append([{
            "text": "🌷 " + str(p.get("name", "محصول")),
            "callback_data": "p:" + str(p["id"])
        }])

    send(chat_id, "🛍 محصولات گالری نفیس\n\nیک محصول را انتخاب کن:", {
        "inline_keyboard": buttons
    })

def price_number(value):
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits else 0

def show_cart(chat_id):
    items = carts.get(chat_id, [])

    if not items:
        send(chat_id, "🛒 سبد خریدت خالی است.")
        return

    total = 0
    lines = ["🛒 سبد خرید شما:\n"]

    for i, item in enumerate(items):
        subtotal = item["price"] * item["qty"]
        total += subtotal
        lines.append(
            f"{i + 1}. {item['name']}\n"
            f"رنگ: {item['color']} | سایز: {item['size']}\n"
            f"تعداد: {item['qty']} | مبلغ: {subtotal:,}"
        )

    lines.append(f"\n💰 جمع کل: {total:,}")

    send(chat_id, "\n\n".join(lines), {
        "inline_keyboard": [[{
            "text": "✅ ثبت سفارش",
            "callback_data": "checkout"
        }]]
    })

def add_to_cart(chat_id, pid):
    selected = pending.get(chat_id)

    if not selected or selected["pid"] != pid:
        send(chat_id, "لطفاً دوباره محصول را انتخاب کن.")
        return

    if not selected["color"] or not selected["size"]:
        send(chat_id, "اول رنگ و سایز را انتخاب کن.")
        return

    product = find_product(pid)

    if not product:
        send(chat_id, "این محصول دیگر موجود نیست.")
        return

    item = {
        "id": pid,
        "name": product.get("name", "محصول"),
        "price": price_number(product.get("price", 0)),
        "qty": selected["qty"],
        "color": selected["color"],
        "size": selected["size"]
    }

    carts.setdefault(chat_id, []).append(item)
    pending.pop(chat_id, None)

    send(chat_id, "✅ محصول به سبد خرید اضافه شد.", {
        "inline_keyboard": [
            [{"text": "🛒 مشاهده سبد خرید", "callback_data": "cart"}],
            [{"text": "🛍 ادامه خرید", "callback_data": "products"}]
        ]
    })

def start_checkout(chat_id):
    if not carts.get(chat_id):
        send(chat_id, "سبد خریدت خالی است.")
        return

    checkout[chat_id] = {"step": "name"}
    send(chat_id, "👤 لطفاً نام و نام خانوادگی خود را بفرست.")

def finish_order(chat_id, phone):
    data = load_data()
    cart = carts.get(chat_id, [])

    if not cart:
        send(chat_id, "سبد خرید خالی است.")
        return

    valid_items = []
    total = 0

    for item in cart:
        product = next(
            (p for p in data["products"]
             if int(p.get("id", -1)) == item["id"]),
            None
        )

        if not product:
            send(chat_id, "یکی از محصولات حذف شده است. سبد خرید را بررسی کن.")
            return

        colors = choices(product.get("color"))
        sizes = choices(product.get("size"))

        if item["color"] not in colors or item["size"] not in sizes:
            send(chat_id, "رنگ یا سایز یکی از محصولات تغییر کرده است. دوباره انتخاب کن.")
            return

        price = price_number(product.get("price", 0))
        qty = max(1, min(20, int(item["qty"])))
        subtotal = price * qty
        total += subtotal

        valid_items.append({
            "id": item["id"],
            "name": product.get("name", "محصول"),
            "price": str(price),
            "qty": qty,
            "color": item["color"],
            "size": item["size"]
        })

    customer_name = checkout[chat_id]["name"]

    order = {
        "id": len(data["orders"]) + 1,
        "name": customer_name,
        "phone": phone,
        "items": valid_items,
        "total": total,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "در انتظار بررسی"
    }

    data["orders"].append(order)
    save_data(data)

    message = (
        "🛍 سفارش جدید گالری نفیس\n\n"
        f"شماره سفارش: {order['id']}\n"
        f"نام: {customer_name}\n"
        f"تلفن: {phone}\n\n"
    )

    for item in valid_items:
        message += (
            f"🌷 {item['name']}\n"
            f"تعداد: {item['qty']}\n"
            f"رنگ: {item['color']}\n"
            f"سایز: {item['size']}\n\n"
        )

    message += f"💰 مبلغ کل: {total:,}"

    if str(ADMIN_ID) != "0":
        send(ADMIN_ID, message)

    carts.pop(chat_id, None)
    checkout.pop(chat_id, None)

    send(
        chat_id,
        f"🎉 سفارش شما با موفقیت ثبت شد!\n"
        f"شماره سفارش: {order['id']}\n"
        "مدیر فروشگاه برای هماهنگی با شما تماس می‌گیرد.",
        main_menu(chat_id)
    )

def show_orders(chat_id):
    if str(chat_id) != str(ADMIN_ID):
        return

    orders = load_data()["orders"]

    if not orders:
        send(chat_id, "هنوز سفارشی ثبت نشده است.")
        return

    for order in orders[-15:]:
        if not isinstance(order, dict):
            continue

        message = (
            f"📦 سفارش شماره {order.get('id')}\n"
            f"نام: {order.get('name')}\n"
            f"تلفن: {order.get('phone')}\n"
            f"مبلغ: {order.get('total')}\n"
            f"وضعیت: {order.get('status')}\n"
        )

        send(chat_id, message)

def handle_callback(query):
    chat_id = query["message"]["chat"]["id"]
    callback_id = query["id"]
    value = query.get("data", "")

    if value == "noop":
        answer_callback(callback_id)
        return

    if value == "products":
        answer_callback(callback_id)
        show_products(chat_id)
        return

    if value == "cart":
        answer_callback(callback_id)
        show_cart(chat_id)
        return

    if value == "checkout":
        answer_callback(callback_id)
        start_checkout(chat_id)
        return

    parts = value.split(":")

    if parts[0] == "p" and len(parts) == 2:
        product = find_product(int(parts[1]))
        answer_callback(callback_id)

        if product:
            send_product(chat_id, product)
        else:
            send(chat_id, "محصول پیدا نشد.")
        return

    if len(parts) == 3 and parts[0] in ("c", "s"):
        pid = int(parts[1])
        index = int(parts[2])
        selected = pending.get(chat_id)

        if not selected or selected["pid"] != pid:
            answer_callback(callback_id, "دوباره محصول را انتخاب کن.")
            return

        product = find_product(pid)

        if not product:
            answer_callback(callback_id, "محصول پیدا نشد.")
            return

        field = "color" if parts[0] == "c" else "size"
        options = choices(product.get(field))

        if index < 0 or index >= len(options):
            answer_callback(callback_id, "انتخاب نامعتبر است.")
            return

        selected[field] = options[index]
        answer_callback(callback_id, "انتخاب شد: " + options[index])
        return

    if len(parts) == 2 and parts[0] in ("q+", "q-"):
        pid = int(parts[1])
        selected = pending.get(chat_id)

        if selected and selected["pid"] == pid:
            change = 1 if parts[0] == "q+" else -1
            selected["qty"] = max(1, min(20, selected["qty"] + change))
            answer_callback(callback_id, "تعداد: " + str(selected["qty"]))
        else:
            answer_callback(callback_id, "دوباره محصول را انتخاب کن.")
        return

    if len(parts) == 2 and parts[0] == "add":
        answer_callback(callback_id)
        add_to_cart(chat_id, int(parts[1]))
        return

    answer_callback(callback_id)

def handle_message(msg):
    chat_id = msg["chat"]["id"]
    text = msg.get("text", "")

    if text == "/start":
        checkout.pop(chat_id, None)
        send(chat_id, "🌷 به فروشگاه گالری نفیس خوش آمدید!", main_menu(chat_id))
        return

    if text == "/cancel" or text == "❌ لغو عملیات":
        checkout.pop(chat_id, None)
        pending.pop(chat_id, None)
        send(chat_id, "عملیات لغو شد.", main_menu(chat_id))
        return

    if text == "🛍 مشاهده محصولات":
        show_products(chat_id)
        return

    if text == "🛒 سبد خرید":
        show_cart(chat_id)
        return

    if text == "📦 سفارش‌های مشتریان" or text == "/orders":
        show_orders(chat_id)
        return

    if chat_id in checkout:
        state = checkout[chat_id]

        if state["step"] == "name":
            if len(text.strip()) < 2:
                send(chat_id, "لطفاً نام معتبر وارد کن.")
                return

            state["name"] = text.strip()
            state["step"] = "phone"
            send(chat_id, "📱 حالا شماره تماس خود را بفرست.")
            return

        if state["step"] == "phone":
            phone = text.strip()

            if len(phone) < 8 or len(phone) > 20:
                send(chat_id, "شماره تماس معتبر نیست. دوباره بفرست.")
                return

            finish_order(chat_id, phone)
            return

    send(chat_id, "از دکمه‌های منو استفاده کن.", main_menu(chat_id))

def main():
    print("NAFIS GALLERY SHOP BOT IS ONLINE")
    print("Admin configured:", str(ADMIN_ID) != "0")

    offset = None

    while True:
        try:
            result = requests.get(
                API + "getUpdates",
                params={"offset": offset, "timeout": 30},
                timeout=35
            ).json()

            if not result.get("ok"):
                print("Telegram response error:", result)
                time.sleep(3)
                continue

            for update in result.get("result", []):
                offset = update["update_id"] + 1

                try:
                    if "message" in update:
                        handle_message(update["message"])
                    elif "callback_query" in update:
                        handle_callback(update["callback_query"])
                except Exception as e:
                    print("Update error:", e)

        except Exception as e:
            print("Connection error:", e)
            time.sleep(3)

if __name__ == "__main__":
    main()

