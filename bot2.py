import telebot
from telebot import types
from PIL import Image, ImageDraw, ImageFont
import qrcode
import os
import uuid
import json
import requests
import time
import threading

BOT_TOKEN = "8846879852:AAFcCIc_5HQL6Dpw3KPGEontZ86q091alQ0"
DEEPSEEK_API = "ВАШ_DEEPSEEK_API_КЛЮЧ"
TINKOFF_API_KEY = "ВАШ_TINKOFF_API_КЛЮЧ"
PRICE_RUB = 99
PAYMENT_PHONE = "+7 914 575-05-51"
PAYMENT_CARD = "2200 7020 4206 4332"
ADMIN_ID = 1943192140

bot = telebot.TeleBot(BOT_TOKEN)
os.makedirs("orders", exist_ok=True)
os.makedirs("temp", exist_ok=True)
os.makedirs("cards", exist_ok=True)

user_data = {}
ORDERS_FILE = "orders/orders.json"

def load_orders():
    if os.path.exists(ORDERS_FILE):
        with open(ORDERS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

def save_orders(orders):
    with open(ORDERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(orders, f, ensure_ascii=False, indent=2)

orders_db = load_orders()

def ask_deepseek(prompt):
    if not DEEPSEEK_API or DEEPSEEK_API == "ВАШ_DEEPSEEK_API_КЛЮЧ":
        return None
    try:
        response = requests.post(
            "https://api.deepseek.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {DEEPSEEK_API}",
                "Content-Type": "application/json"
            },
            json={
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": "Ты дизайнер карточек для Wildberries и Ozon. Возвращай ТОЛЬКО JSON: {\"title\": \"название\", \"texts\": [\"надпись 1\", \"надпись 2\"], \"colors\": {\"bg\": \"#FFFFFF\", \"accent\": \"#6C2BD9\", \"text\": \"#000000\"}, \"style\": \"стиль\"}"},
                    {"role": "user", "content": f"Дизайн карточки: {prompt}. Только JSON."}
                ],
                "temperature": 0.8,
                "max_tokens": 400
            },
            timeout=15
        )
        if response.status_code == 200:
            return response.json()["choices"][0]["message"]["content"].strip()
        return None
    except:
        return None

def check_tinkoff_payment(order_id, amount):
    """Проверка платежа через API Т-Банка"""
    if not TINKOFF_API_KEY or TINKOFF_API_KEY == "ВАШ_TINKOFF_API_КЛЮЧ":
        return None
    
    try:
        # Используем API Т-Банка для проверки последних операций
        url = "https://business.tinkoff.ru/openapi/api/v1/statement"
        headers = {
            "Authorization": f"Bearer {TINKOFF_API_KEY}",
            "Content-Type": "application/json"
        }
        params = {
            "accountNumber": PAYMENT_CARD.replace(" ", ""),
            "from": (datetime.now().replace(hour=0, minute=0, second=0)).isoformat(),
            "to": datetime.now().isoformat()
        }
        
        response = requests.get(url, headers=headers, params=params, timeout=10)
        
        if response.status_code == 200:
            operations = response.json().get("operations", [])
            for op in operations:
                if op.get("amount") == amount and op.get("status") == "SUCCESS":
                    return True
        return False
    except:
        return None

def auto_check_payments():
    """Фоновый поток для автоматической проверки платежей"""
    while True:
        try:
            for order_id, order in list(orders_db.items()):
                if order["status"] == "waiting_pay":
                    # Проверяем не старше 30 минут
                    created = order.get("created_at", "")
                    if created:
                        created_time = datetime.fromisoformat(created)
                        if (datetime.now() - created_time).seconds > 1800:  # 30 минут
                            orders_db[order_id]["status"] = "expired"
                            save_orders(orders_db)
                            continue
                    
                    # Проверяем платёж
                    result = check_tinkoff_payment(order_id, PRICE_RUB)
                    
                    if result:
                        # Платёж найден — автоматически подтверждаем
                        orders_db[order_id]["status"] = "checking"
                        save_orders(orders_db)
                        
                        # Генерируем и отправляем карточки
                        process_paid_order(order_id)
                        
                        # Уведомляем админа
                        bot.send_message(ADMIN_ID,
                            f"✅ *Авто-оплата!*\nЗаказ: `#{order_id}`\nСумма: {PRICE_RUB} ₽\nСтатус: отправлено",
                            parse_mode="Markdown")
            
            time.sleep(10)  # Проверяем каждые 10 секунд
            
        except Exception as e:
            print(f"Ошибка проверки: {e}")
            time.sleep(30)

def process_paid_order(order_id):
    """Обработка оплаченного заказа"""
    order = orders_db[order_id]
    
    for i, photo_path in enumerate(order["photo_paths"]):
        card_path = generate_smart_card(
            photo_path,
            order.get("ai_design", {}),
            i + 1,
            len(order["photo_paths"])
        )
        
        with open(card_path, 'rb') as f:
            if i == 0:
                bot.send_photo(
                    order["user_id"],
                    f,
                    caption=f"✅ *Оплата получена! Заказ #{order_id}*\n{order.get('ai_design', {}).get('title', '')}\n\nСпасибо за заказ!",
                    parse_mode="Markdown"
                )
            else:
                bot.send_photo(order["user_id"], f)
        
        try:
            os.remove(card_path)
        except:
            pass
    
    for path in order["photo_paths"]:
        try:
            os.remove(path)
        except:
            pass
    
    orders_db[order_id]["status"] = "done"
    save_orders(orders_db)

def main_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(types.KeyboardButton("📸 Создать карточку"), types.KeyboardButton("💳 Оплата"))
    kb.row(types.KeyboardButton("📋 Мои заказы"), types.KeyboardButton("❓ Помощь"))
    return kb

def pay_keyboard(order_id):
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("✅ Я оплатил", callback_data=f"paid_{order_id}"),
        types.InlineKeyboardButton("🔄 Проверить оплату", callback_data=f"check_{order_id}")
    )
    return kb

def confirm_keyboard(order_id):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("✅ Подтвердить вручную", callback_data=f"confirm_{order_id}"))
    return kb

@bot.message_handler(commands=['start'])
def start(message):
    bot.send_message(message.chat.id,
        "🎨 *CardForge AI*\n\n"
        "📸 Отправьте фото и опишите словами дизайн карточки\n"
        "🤖 AI создаст уникальный дизайн\n"
        "💳 Автоматическая проверка оплаты\n\n"
        "💰 Цена: *99 ₽* за комплект\n\n"
        "Нажмите *📸 Создать карточку*",
        parse_mode="Markdown", reply_markup=main_keyboard())

@bot.message_handler(func=lambda m: m.text == "📸 Создать карточку")
def new_order(message):
    user_data[message.from_user.id] = {"photos": [], "prompt": ""}
    msg = bot.send_message(message.chat.id,
        "📸 Отправьте фото товара (до 5 штук).\nКогда закончите — нажмите *«✅ Готово»*",
        parse_mode="Markdown",
        reply_markup=types.ReplyKeyboardMarkup(resize_keyboard=True).add(types.KeyboardButton("✅ Готово")))
    bot.register_next_step_handler(msg, collect_photos)

def collect_photos(message):
    user_id = message.from_user.id
    if message.text == "✅ Готово":
        if len(user_data[user_id]["photos"]) == 0:
            msg = bot.send_message(message.chat.id, "❌ Отправьте хотя бы одно фото!")
            bot.register_next_step_handler(msg, collect_photos)
            return
        bot.send_message(message.chat.id,
            "📝 Опишите словами какую карточку хотите.\n\n"
            "Например:\n«Белая карточка, золотая рамка, надпись ПРЕМИУМ сверху, цена 5000 ₽ снизу, минимализм»",
            reply_markup=types.ReplyKeyboardRemove())
        bot.register_next_step_handler(message, get_prompt)
        return
    if message.photo:
        file_id = message.photo[-1].file_id
        file_info = bot.get_file(file_id)
        downloaded = bot.download_file(file_info.file_path)
        photo_num = len(user_data[user_id]["photos"]) + 1
        photo_path = f"temp/{user_id}_{photo_num}.jpg"
        with open(photo_path, 'wb') as f:
            f.write(downloaded)
        user_data[user_id]["photos"].append(photo_path)
        if len(user_data[user_id]["photos"]) >= 5:
            bot.send_message(message.chat.id, "📸 Максимум: 5 фото\n\nОпишите словами дизайн:", reply_markup=types.ReplyKeyboardRemove())
            bot.register_next_step_handler(message, get_prompt)
        else:
            msg = bot.send_message(message.chat.id,
                f"📸 Фото *{len(user_data[user_id]['photos'])}/5*\nОтправьте ещё или нажмите *«✅ Готово»*",
                parse_mode="Markdown",
                reply_markup=types.ReplyKeyboardMarkup(resize_keyboard=True).add(types.KeyboardButton("✅ Готово")))
            bot.register_next_step_handler(msg, collect_photos)

def get_prompt(message):
    user_id = message.from_user.id
    user_data[user_id]["prompt"] = message.text
    
    bot.send_message(message.chat.id, "⏳ AI анализирует запрос...")
    
    ai_result = ask_deepseek(message.text)
    
    if ai_result:
        try:
            ai_json = json.loads(ai_result.replace("```json", "").replace("```", "").strip())
        except:
            ai_json = {
                "title": "Товар",
                "texts": [message.text[:30]],
                "colors": {"bg": "#FFFFFF", "accent": "#6C2BD9", "text": "#000000"},
                "style": "стандартный"
            }
        
        order_id = str(uuid.uuid4())[:8]
        data = user_data[user_id]
        
        photo_paths = []
        for i, path in enumerate(data["photos"]):
            new_path = f"temp/{order_id}_{i}.jpg"
            try:
                os.rename(path, new_path)
            except:
                pass
            photo_paths.append(new_path)
        
        orders_db[order_id] = {
            "order_id": order_id,
            "user_id": user_id,
            "username": message.from_user.username or "нет",
            "photo_paths": photo_paths,
            "prompt": data["prompt"],
            "ai_design": ai_json,
            "status": "waiting_pay",
            "created_at": datetime.now().isoformat()
        }
        save_orders(orders_db)
        del user_data[user_id]
        
        preview = (
            f"🎨 *AI создал дизайн:*\n\n"
            f"📝 Заголовок: *{ai_json.get('title', '')}*\n"
            f"💬 Текст: {', '.join(ai_json.get('texts', [])[:2])}\n"
            f"🎨 Стиль: {ai_json.get('style', '')}\n\n"
            f"💰 К оплате: *{PRICE_RUB} ₽*"
        )
        
        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(f"https://www.tbank.ru/sbp/79145750551?amount={PRICE_RUB}")
        qr.make(fit=True)
        qr_img = qr.make_image(fill_color="black", back_color="white")
        qr_path = f"temp/qr_{order_id}.png"
        qr_img.save(qr_path)
        
        with open(qr_path, 'rb') as f:
            bot.send_photo(message.chat.id, f,
                caption=f"{preview}\n\n📱 СБП: `{PAYMENT_PHONE}`\n💳 Карта: `{PAYMENT_CARD}`\n\nОплата проверяется *автоматически* каждые 10 секунд.",
                parse_mode="Markdown", reply_markup=pay_keyboard(order_id))
        os.remove(qr_path)
    else:
        bot.send_message(message.chat.id, "❌ Ошибка AI. Попробуйте ещё раз.", reply_markup=main_keyboard())

@bot.callback_query_handler(func=lambda call: call.data.startswith("paid_"))
def paid(call):
    order_id = call.data.replace("paid_", "")
    if order_id not in orders_db:
        bot.answer_callback_query(call.id, "❌ Не найден")
        return
    
    bot.edit_message_caption(
        caption=f"🔄 Проверяю оплату заказа `#{order_id}`...\n\nЭто займёт до 10 секунд.",
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        parse_mode="Markdown")
    
    # Проверяем сразу
    result = check_tinkoff_payment(order_id, PRICE_RUB)
    
    if result:
        process_paid_order(order_id)
        bot.edit_message_caption(
            caption=f"✅ *Оплата подтверждена! #{order_id}*\nКарточки отправлены!",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            parse_mode="Markdown")
    elif result is False:
        bot.edit_message_caption(
            caption=f"❌ Оплата не найдена.\n\nПроверьте платёж и нажмите кнопку ниже.\n\nЗаказ: `#{order_id}`",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            parse_mode="Markdown",
            reply_markup=pay_keyboard(order_id))
    else:
        # API недоступен — отправляем админу
        orders_db[order_id]["status"] = "checking"
        save_orders(orders_db)
        order = orders_db[order_id]
        bot.send_message(ADMIN_ID,
            f"🔔 *Ручная проверка!*\nЗаказ: `#{order_id}`\nКлиент: @{order['username']}\nСумма: {PRICE_RUB} ₽",
            parse_mode="Markdown", reply_markup=confirm_keyboard(order_id))
        bot.edit_message_caption(
            caption=f"⏳ Заказ `#{order_id}` проверяется администратором...",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            parse_mode="Markdown")
    
    bot.answer_callback_query(call.id, "✅ Проверено")

@bot.callback_query_handler(func=lambda call: call.data.startswith("check_"))
def check_payment(call):
    order_id = call.data.replace("check_", "")
    result = check_tinkoff_payment(order_id, PRICE_RUB)
    
    if result:
        process_paid_order(order_id)
        bot.edit_message_caption(
            caption=f"✅ *Нашёл! #{order_id}*\nКарточки отправлены!",
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            parse_mode="Markdown")
    else:
        bot.answer_callback_query(call.id, "❌ Оплата пока не найдена. Попробуйте через 10 секунд.", show_alert=True)

@bot.callback_query_handler(func=lambda call: call.data.startswith("confirm_"))
def confirm(call):
    order_id = call.data.replace("confirm_", "")
    process_paid_order(order_id)
    bot.send_message(call.message.chat.id, f"✅ #{order_id} готов!")
    bot.answer_callback_query(call.id, "✅ Отправлено")

@bot.message_handler(func=lambda m: m.text == "💳 Оплата")
def pay_info(message):
    bot.send_message(message.chat.id,
        f"💳 *Оплата*\n\n📱 СБП: `{PAYMENT_PHONE}`\n💳 Карта: `{PAYMENT_CARD}`\n💰 Цена: *{PRICE_RUB} ₽*\n\nОплата проверяется автоматически",
        parse_mode="Markdown", reply_markup=main_keyboard())

@bot.message_handler(func=lambda m: m.text == "📋 Мои заказы")
def my_orders(message):
    user_orders = {k: v for k, v in orders_db.items() if v["user_id"] == message.from_user.id}
    if not user_orders:
        bot.send_message(message.chat.id, "📋 Заказов нет", reply_markup=main_keyboard())
        return
    text = "📋 *Заказы:*\n\n"
    for oid, o in list(user_orders.items())[-5:]:
        s = {"waiting_pay": "💳", "checking": "🔄", "done": "✅"}.get(o["status"], "❓")
        text += f"{s} `#{oid}` | {o.get('prompt','')[:20]}\n"
    bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=main_keyboard())

@bot.message_handler(func=lambda m: m.text == "❓ Помощь")
def help_cmd(message):
    bot.send_message(message.chat.id,
        "❓ *Помощь*\n\n"
        "1️⃣ Отправьте фото\n2️⃣ Опишите дизайн\n3️⃣ AI создаст карточку\n4️⃣ Оплатите 99 ₽\n5️⃣ Получите результат\n\n"
        "💡 Оплата проверяется *автоматически* каждые 10 секунд.\n"
        "Если не пришло — нажмите *🔄 Проверить оплату*",
        parse_mode="Markdown", reply_markup=main_keyboard())

def hex_to_rgb(hex_color):
    hex_color = hex_color.lstrip('#')
    return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))

def generate_smart_card(photo_path, design, num, total):
    img = Image.open(photo_path).convert("RGBA")
    colors = design.get("colors", {})
    bg_color = hex_to_rgb(colors.get("bg", "#FFFFFF"))
    accent = hex_to_rgb(colors.get("accent", "#6C2BD9"))
    text_color = hex_to_rgb(colors.get("text", "#000000"))
    
    canvas = Image.new("RGBA", (1000, 1000), bg_color + (255,))
    draw = ImageDraw.Draw(canvas)
    
    img_w, img_h = img.size
    target_w, target_h = 800, 650
    ratio = min(target_w / img_w, target_h / img_h)
    new_w, new_h = int(img_w * ratio), int(img_h * ratio)
    img = img.resize((new_w, new_h), Image.LANCZOS)
    
    shadow = Image.new("RGBA", (new_w + 30, new_h + 30), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for i in range(15, 0, -1):
        sd.rounded_rectangle([i, i, new_w + 30 - i, new_h + 30 - i], radius=20, fill=(0, 0, 0, int(5 * (15 - i))))
    
    img_x = (1000 - new_w) // 2
    img_y = 180
    canvas.paste(shadow, (img_x - 15, img_y - 15), shadow)
    
    mask = Image.new("L", (new_w, new_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, new_w, new_h], radius=16, fill=255)
    canvas.paste(img, (img_x, img_y), mask)
    
    try:
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 36)
        font_text = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 22)
        font_small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
    except:
        font_title = ImageFont.load_default()
        font_text = ImageFont.load_default()
        font_small = ImageFont.load_default()
    
    draw.rectangle([0, 0, 1000, 110], fill=accent)
    title = design.get("title", "ТОВАР")
    draw.text((500, 55), title.upper(), fill="white", anchor="mm", font=font_title)
    draw.text((970, 20), f"{num}/{total}", fill="white", anchor="ra", font=font_small)
    
    texts = design.get("texts", [])
    if texts:
        panel = Image.new("RGBA", (1000, 150), (255, 255, 255, 230))
        canvas.paste(panel, (0, 850), panel)
        draw.line([(0, 850), (1000, 850)], fill=accent, width=2)
        y = 870
        for t in texts[:3]:
            draw.text((50, y), f"• {t}", fill=text_color, font=font_text)
            y += 35
    
    draw.text((500, 500), "AI DESIGN", fill=accent + (40,), anchor="mm", font=font_title)
    
    result = Image.new("RGB", (1000, 1000), bg_color)
    result.paste(canvas, (0, 0), canvas)
    path = f"cards/card_{uuid.uuid4().hex[:8]}.jpg"
    result.save(path, "JPEG", quality=95)
    return path

# Запуск фоновой проверки платежей
from datetime import datetime
checking_thread = threading.Thread(target=auto_check_payments, daemon=True)
checking_thread.start()

print("Bot started with auto-payment check!")
bot.infinity_polling()