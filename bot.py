import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
import os, json

TOKEN = os.environ.get("BOT_TOKEN")
CHANNEL = "@LOCK220"
bot = telebot.TeleBot(TOKEN)

try:
    with open("users.json") as f:
        data = json.load(f)
except:
    data = {"users": {}, "refs": {}, "phones": {}}

def save():
    with open("users.json", "w") as f:
        json.dump(data, f)

def check_join(user_id):
    try:
        m = bot.get_chat_member(CHANNEL, user_id)
        return m.status in ["member", "administrator", "creator"]
    except:
        return False

def get_refs(user_id):
    return data["refs"].get(str(user_id), 0)

@bot.message_handler(commands=['start'])
def start(message):
    user_id = str(message.from_user.id)
    args = message.text.split()
    if len(args) > 1:
        ref_id = args[1]
        if ref_id != user_id and user_id not in data["users"]:
            data["refs"][ref_id] = data["refs"].get(ref_id, 0) + 1
            data["users"][user_id] = ref_id
            save()

    if not check_join(message.from_user.id):
        markup = InlineKeyboardMarkup()
        markup.add(InlineKeyboardButton("اشترك في القناة 📢", url="https://t.me/LOCK220"))
        markup.add(InlineKeyboardButton("تحققت ✅", callback_data="check"))
        bot.send_message(message.chat.id, "عشان تكمل لازم تشترك في القناة الأول 👇", reply_markup=markup)
        return

    if get_refs(user_id) < 5:
        markup = InlineKeyboardMarkup()
        markup.add(InlineKeyboardButton("احالاتي 👥", callback_data="myrefs"))
        markup.add(InlineKeyboardButton("رابط الاحالة بتاعي 🔗", callback_data="mylink"))
        bot.send_message(message.chat.id, f"لازم تجيب 5 احالات عشان البوت يتفتح 🔒\nاحالاتك دلوقتي: {get_refs(user_id)}/5\nابعت رابطك لصحابك 👇", reply_markup=markup)
        return

    ask_phone(message)

def ask_phone(message):
    markup = ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
    markup.add(KeyboardButton("ابعت رقمي 📱", request_contact=True))
    bot.send_message(message.chat.id, "تمام كملت الـ 5 احالات ✅\nابعت رقمك عشان نسجله:", reply_markup=markup)

@bot.message_handler(content_types=['contact'])
def get_phone(message):
    phone = message.contact.phone_number
    data["phones"][str(message.from_user.id)] = phone
    save()
    bot.send_message(message.chat.id, "تم استلام رقمك ✅\nجاري تجهيز خطوات التفعيل...", reply_markup=telebot.types.ReplyKeyboardRemove())
    bot.send_message(message.chat.id, "دي خطوات التفعيل، اعملها بنفسك من موبايلك:\n\n1- حوّل نظامك لـ 270\n2- اشحن كارت حكاية ميني بـ 30ج\n3- كمل باقي الخطوات من My Etisalat\n\nلو وقفت في خطوة ابعتلي هنا.")

@bot.callback_query_handler(func=lambda c: True)
def check(c):
    if c.data == "check":
        if check_join(c.from_user.id):
            bot.delete_message(c.message.chat.id, c.message.message_id)
            c.message.text = "/start"
            start(c.message)
        else:
            bot.answer_callback_query(c.callback_query.id, "لسه مشتركتش في القناة!", show_alert=True)
    if c.data == "myrefs":
        bot.send_message(c.message.chat.id, f"عدد احالاتك: {get_refs(c.from_user.id)}/5 👥")
    if c.data == "mylink":
        link = f"https://t.me/{bot.get_me().username}?start={c.from_user.id}"
        bot.send_message(c.message.chat.id, f"رابط الاحالة بتاعك:\n{link}\n\nابعتو لـ 5 صحابك عشان البوت يتفتح 🔓")

bot.infinity_polling()
