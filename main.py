"""
Telegram referral bot (Python 3.10+)
- Required channel membership
- 5 verified referrals unlock the service flow
- 6 verified referrals unlock the guide
- Referral owner gets a notification for each verified new member
- Admin: /admin, /stats, /broadcast, /ban USER_ID, /unban USER_ID, /setchannel @channel
- Email is used only for the current interaction: it is NOT saved, logged, or sent to the admin.
- The final success wording is explicitly identified as a demo so users are not misled.
"""

import logging
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ChatMemberStatus
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# Put a NEW token from BotFather here. Do not share it with anyone.
BOT_TOKEN = "9198277593:AAFW2MfM1Xe6YeUH5p0DQQ0UBvPeiyDNQ9g"

ADMIN_ID = 8134454467
CHANNEL = "@LOCK220"
REFERRALS_TO_UNLOCK = 5
REFERRALS_FOR_GUIDE = 6
DB_PATH = "referral_bot.sqlite3"

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
# Avoid logging message contents (including user email addresses).
logger = logging.getLogger("referral_bot")


def db():
    return sqlite3.connect(DB_PATH)


def init_db():
    with closing(db()) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                referrer_id INTEGER,
                referrals INTEGER NOT NULL DEFAULT 0,
                joined_at TEXT NOT NULL,
                is_banned INTEGER NOT NULL DEFAULT 0
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS credited_referrals (
                referred_id INTEGER PRIMARY KEY,
                referrer_id INTEGER NOT NULL,
                credited_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        con.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES('channel', ?)",
            (CHANNEL,),
        )
        con.commit()


def get_channel():
    with closing(db()) as con:
        row = con.execute(
            "SELECT value FROM settings WHERE key='channel'"
        ).fetchone()
    return row[0] if row else CHANNEL


def set_channel(value: str):
    with closing(db()) as con:
        con.execute(
            "INSERT INTO settings(key, value) VALUES('channel', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (value,),
        )
        con.commit()


def get_user(user_id: int):
    with closing(db()) as con:
        return con.execute(
            "SELECT user_id, username, first_name, referrer_id, referrals, "
            "joined_at, is_banned FROM users WHERE user_id=?",
            (user_id,),
        ).fetchone()


def is_banned(user_id: int) -> bool:
    row = get_user(user_id)
    return bool(row and row[6])


def add_user(user, referrer_id=None):
    existing = get_user(user.id)
    if existing:
        with closing(db()) as con:
            con.execute(
                "UPDATE users SET username=?, first_name=? WHERE user_id=?",
                (user.username or "", user.first_name or "", user.id),
            )
            con.commit()
        return False

    # Ignore self-referrals and invalid referrers.
    if referrer_id == user.id or not get_user(referrer_id) if referrer_id else False:
        referrer_id = None

    with closing(db()) as con:
        con.execute(
            "INSERT INTO users(user_id, username, first_name, referrer_id, joined_at) "
            "VALUES(?,?,?,?,?)",
            (
                user.id,
                user.username or "",
                user.first_name or "",
                referrer_id,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        con.commit()
    return True


def referral_count(user_id: int) -> int:
    row = get_user(user_id)
    return int(row[4]) if row else 0


def progress_bar(count: int, target: int) -> str:
    filled = min(count, target)
    return "🟩" * filled + "⬜" * (target - filled)


async def subscribed(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    channel = get_channel()
    try:
        member = await context.bot.get_chat_member(chat_id=channel, user_id=user_id)
        return member.status in (
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
        )
    except (TelegramError, BadRequest):
        return False


async def check_join(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    if not user:
        return False
    if await subscribed(context, user.id):
        return True

    channel = get_channel()
    channel_url = (
        f"https://t.me/{channel.lstrip('@')}"
        if channel.startswith("@")
        else None
    )
    buttons = []
    if channel_url:
        buttons.append([InlineKeyboardButton("📢 اشترك في القناة", url=channel_url)])
    buttons.append([InlineKeyboardButton("✅ تحققت من الاشتراك", callback_data="check_sub")])
    text = (
        "🔒 لازم تشترك في قناة البوت الأول.\n\n"
        "بعد الاشتراك اضغط «تحققت من الاشتراك»."
    )
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            text, reply_markup=InlineKeyboardMarkup(buttons)
        )
    elif update.effective_message:
        await update.effective_message.reply_text(
            text, reply_markup=InlineKeyboardMarkup(buttons)
        )
    return False


async def credit_referral(context: ContextTypes.DEFAULT_TYPE, referred_id: int):
    """Credit once, only after the referred user is verified as a channel member."""
    row = get_user(referred_id)
    if not row:
        return
    referrer_id = row[3]
    if not referrer_id:
        return

    with closing(db()) as con:
        already = con.execute(
            "SELECT 1 FROM credited_referrals WHERE referred_id=?",
            (referred_id,),
        ).fetchone()
        if already:
            return
        con.execute(
            "INSERT INTO credited_referrals(referred_id, referrer_id, credited_at) "
            "VALUES(?,?,?)",
            (referred_id, referrer_id, datetime.now(timezone.utc).isoformat()),
        )
        con.execute(
            "UPDATE users SET referrals=referrals+1 WHERE user_id=?",
            (referrer_id,),
        )
        con.commit()

    try:
        await context.bot.send_message(
            chat_id=referrer_id,
            text="🎉 تم دخول شخص عبر رابطك وتم إضافة نقطة لرصيد إحالاتك.",
        )
    except TelegramError:
        pass


def main_keyboard(user_id: int):
    count = referral_count(user_id)
    rows = [
        [InlineKeyboardButton("🚀 تفعيل الخدمة", callback_data="activate")],
        [InlineKeyboardButton("👥 رابط الإحالة ورصيدي", callback_data="my_ref")],
    ]
    if count >= REFERRALS_FOR_GUIDE:
        rows.append([InlineKeyboardButton("📘 الشرح", callback_data="guide")])
    rows.append([InlineKeyboardButton("🔄 تحديث الاشتراك", callback_data="check_sub")])
    return InlineKeyboardMarkup(rows)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user:
        return
    if is_banned(user.id):
        await update.effective_message.reply_text("تم إيقاف استخدامك للبوت.")
        return

    referrer_id = None
    if context.args:
        arg = context.args[0]
        if arg.startswith("ref_") and arg[4:].isdigit():
            referrer_id = int(arg[4:])

    add_user(user, referrer_id)
    if not await check_join(update, context):
        return

    await credit_referral(context, user.id)
    count = referral_count(user.id)
    text = (
        f"أهلاً {user.first_name or 'بك'} 👋\n\n"
        "أهلاً بيك في البوت.\n"
        f"رصيد إحالاتك: {count}\n"
        f"{progress_bar(count, REFERRALS_TO_UNLOCK)}\n\n"
        f"تحتاج {max(0, REFERRALS_TO_UNLOCK-count)} إحالات لفتح الخدمة."
    )
    await update.effective_message.reply_text(
        text, reply_markup=main_keyboard(user.id)
    )


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = update.effective_user
    if not user or not query:
        return
    if is_banned(user.id):
        await query.answer("تم إيقاف استخدامك للبوت.", show_alert=True)
        return

    if query.data == "check_sub":
        if not await subscribed(context, user.id):
            await query.answer("لسه الاشتراك مش ظاهر. اشترك وحاول تاني.", show_alert=True)
            return
        await credit_referral(context, user.id)
        await query.answer("تم التحقق من الاشتراك ✅")
        await query.edit_message_text(
            "✅ اشتراكك اتأكد.\nاختار من القائمة:",
            reply_markup=main_keyboard(user.id),
        )
        return

    if not await check_join(update, context):
        return

    if query.data == "my_ref":
        me = await context.bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{user.id}"
        count = referral_count(user.id)
        await query.answer()
        await query.edit_message_text(
            "👥 **نظام الإحالات**\n\n"
            f"رصيدك: {count}\n"
            f"{progress_bar(count, REFERRALS_TO_UNLOCK)}\n"
            f"فتح الخدمة: {REFERRALS_TO_UNLOCK} إحالات\n"
            f"فتح الشرح: {REFERRALS_FOR_GUIDE} إحالات إجمالاً\n\n"
            f"رابطك:\n`{link}`",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]]
            ),
        )
    elif query.data == "activate":
        if referral_count(user.id) < REFERRALS_TO_UNLOCK:
            await query.answer(
                f"تحتاج {REFERRALS_TO_UNLOCK-referral_count(user.id)} إحالات إضافية.",
                show_alert=True,
            )
            return
        context.user_data["awaiting_email"] = True
        await query.answer()
        await query.edit_message_text(
            "📧 ابعت الإيميل فقط للمتابعة.\n"
            "لا تبعت كلمة المرور أو أي بيانات دخول سرية.\n\n"
            "لن يتم حفظ الإيميل أو إرساله للأدمن."
        )
    elif query.data == "guide":
        if referral_count(user.id) < REFERRALS_FOR_GUIDE:
            await query.answer("الشرح يفتح عند 6 إحالات إجمالاً.", show_alert=True)
            return
        await query.answer()
        await query.edit_message_text(
            "📘 الشرح:\n"
            "1. افتح تطبيق My Etisalat الرسمي.\n"
            "2. راجع الباقات والخيارات المتاحة لحسابك.\n"
            "3. أكّد أي تغيير من داخل التطبيق فقط بعد مراجعة السعر والشروط.\n"
            "4. لو واجهت مشكلة، تواصل مع دعم اتصالات.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]]
            ),
        )
    elif query.data == "home":
        await query.answer()
        await query.edit_message_text(
            "القائمة الرئيسية:",
            reply_markup=main_keyboard(user.id),
        )


EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


async def email_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.effective_message
    if not user or not message or not context.user_data.get("awaiting_email"):
        return
    if is_banned(user.id):
        return

    email = (message.text or "").strip()
    if not EMAIL_RE.fullmatch(email):
        await message.reply_text("الإيميل مش بصيغة صحيحة. ابعت الإيميل فقط أو /cancel للإلغاء.")
        return

    # Do not store, log, forward, or otherwise use the email.
    context.user_data["awaiting_email"] = False
    try:
        await message.delete()
    except TelegramError:
        pass

    status = await message.reply_text("⏳ جاري تحويل النظام...")
    await status.edit_text("✅ تم تحويل النظام.")
    await status.edit_text(
        "✅ تم تفعيل الثغرة بنجاح!\n\n"
        "تنبيه: دي رسالة محاكاة تجريبية فقط، ولم يتم تغيير باقتك أو حسابك فعليًا."
    )
    await message.reply_text(
        "اختار من القائمة:",
        reply_markup=main_keyboard(user.id),
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["awaiting_email"] = False
    await update.effective_message.reply_text(
        "تم الإلغاء.", reply_markup=main_keyboard(update.effective_user.id)
    )


def admin_only(user_id: int) -> bool:
    return user_id == ADMIN_ID


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update.effective_user.id):
        return
    await update.effective_message.reply_text(
        "🛠 لوحة الأدمن\n\n"
        "/stats - الإحصائيات\n"
        "/broadcast نص الرسالة - إذاعة للمستخدمين\n"
        "/ban USER_ID - حظر\n"
        "/unban USER_ID - فك الحظر\n"
        "/setchannel @channel - تغيير قناة الاشتراك"
    )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update.effective_user.id):
        return
    with closing(db()) as con:
        total = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        banned = con.execute("SELECT COUNT(*) FROM users WHERE is_banned=1").fetchone()[0]
        refs = con.execute("SELECT COALESCE(SUM(referrals),0) FROM users").fetchone()[0]
    await update.effective_message.reply_text(
        f"📊 الإحصائيات\nالمستخدمون: {total}\nالمحظورون: {banned}\nالإحالات المؤكدة: {refs}\nالقناة: {get_channel()}"
    )


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update.effective_user.id):
        return
    text_to_send = " ".join(context.args).strip()
    if not text_to_send:
        await update.effective_message.reply_text("استخدم: /broadcast نص الرسالة")
        return
    with closing(db()) as con:
        ids = con.execute("SELECT user_id FROM users WHERE is_banned=0").fetchall()
    sent = 0
    failed = 0
    for (uid,) in ids:
        try:
            await context.bot.send_message(uid, text_to_send)
            sent += 1
        except TelegramError:
            failed += 1
    await update.effective_message.reply_text(f"انتهى البث.\nتم الإرسال: {sent}\nفشل: {failed}")


async def ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update.effective_user.id):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("استخدم: /ban USER_ID")
        return
    uid = int(context.args[0])
    with closing(db()) as con:
        con.execute("UPDATE users SET is_banned=1 WHERE user_id=?", (uid,))
        con.commit()
    await update.effective_message.reply_text("تم الحظر.")


async def unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update.effective_user.id):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("استخدم: /unban USER_ID")
        return
    uid = int(context.args[0])
    with closing(db()) as con:
        con.execute("UPDATE users SET is_banned=0 WHERE user_id=?", (uid,))
        con.commit()
    await update.effective_message.reply_text("تم فك الحظر.")


async def setchannel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update.effective_user.id):
        return
    if not context.args:
        await update.effective_message.reply_text("استخدم: /setchannel @channel")
        return
    channel = context.args[0].strip()
    if not channel.startswith("@"):
        await update.effective_message.reply_text("اكتب اسم القناة بالشكل @channel.")
        return
    set_channel(channel)
    await update.effective_message.reply_text(
        f"تم تغيير قناة الاشتراك إلى {channel}.\n"
        "تأكد أن البوت مشرف في القناة الجديدة."
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    # Do not log exception details that might include user-supplied message content.
    logger.error("An unexpected bot error occurred.")


def main():
    if not BOT_TOKEN or BOT_TOKEN == "PUT_NEW_BOT_TOKEN_HERE":
        raise RuntimeError(
            "ضع توكنًا جديدًا من BotFather في BOT_TOKEN داخل ملف bot.py"
        )

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CommandHandler("ban", ban))
    app.add_handler(CommandHandler("unban", unban))
    app.add_handler(CommandHandler("setchannel", setchannel))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, email_handler))
    app.add_error_handler(error_handler)

    logger.info("Bot is starting.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
  
