import os
from pathlib import Path
import sqlite3
import random
import asyncio
from aiohttp import web
import json
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, ConversationHandler, ContextTypes, filters

load_dotenv()
from webapp_api import create_api_app
TOKEN = os.getenv("BOT_TOKEN")

DB_PATH = Path(os.getenv("DATABASE_PATH", str(Path(__file__).resolve().parent / "players.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
db = sqlite3.connect(str(DB_PATH), check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS players (user_id INTEGER PRIMARY KEY, name TEXT, phone TEXT)")
db.commit()

called_numbers = []

NAME, PHONE = range(2)
CARD_NUMBER = 2
DEPOSIT_AMOUNT, DEPOSIT_METHOD, DEPOSIT_PROOF = range(3, 6)
WITHDRAW_AMOUNT, WITHDRAW_METHOD, WITHDRAW_ACCOUNT = range(6, 9)
SUPPORT_MESSAGE = 9

db.execute("""CREATE TABLE IF NOT EXISTS cards (
    card_number INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL
)""")
db.commit()

db.execute("""
CREATE TABLE IF NOT EXISTS bingo_grids (
    card_number INTEGER PRIMARY KEY,
    grid TEXT NOT NULL
)
""")
db.commit()

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📝 ተመዝገብ", callback_data="register")],
        [InlineKeyboardButton("🃏 ካርቴላ", callback_data="card")],
        [InlineKeyboardButton("👤 ፕሮፋይል", callback_data="profile")],
        [InlineKeyboardButton("💰 የኪስ ቦርሳ (Wallet)", callback_data="wallet")],
        [InlineKeyboardButton("📥 ገንዘብ አስገባ (Deposit)", callback_data="demo_deposit")],
        [InlineKeyboardButton("📤 ገንዘብ አውጣ (Withdraw)", callback_data="withdraw_start")],
        [InlineKeyboardButton("📞 Contact Support", callback_data="contact_support")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🎯 እንኳን ወደ Demea Bingo በደህና መጡ!", reply_markup=menu())

async def wallet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    db.execute(
        "INSERT OR IGNORE INTO wallets (user_id) VALUES (?)",
        (user_id,)
    )
    db.commit()

    balance, income = db.execute(
        "SELECT balance, income FROM wallets WHERE user_id=?",
        (user_id,)
    ).fetchone()

    await query.message.reply_text(
        f"💰 የእኔ Wallet\\n"
        f"💵 ቀሪ ሂሳብ: {balance} ብር\\n"
        f"📥 ጠቅላላ ገቢ: {income} ብር\\n"
        "📌 ገንዘብ ማውጣት በAdmin ማረጋገጫ ይፈጸማል።"
    )


async def demo_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        "💰 የDeposit ክፍያ መረጃ\\n\\n"
        "👤 የመለያ ስም: Demeke Neguse Mebera\\n"
        "📱 Telebirr: 0931449126\\n"
        "🏦 CBE Account: 1000244697791\\n"
        "🏛️ Bank Account: 1000244697791\\n"
        "📞 CBE Phone: 0924559663\\n\\n"
        "⚠️ ከ50 ብር በላይ ያስገቡ።\\n"
        "ክፍያውን ካደረጉ በኋላ የሚያስገቡትን ብር መጠን ይጻፉ።"
    )
    return DEPOSIT_AMOUNT


async def receive_deposit_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = int(update.message.text.strip())
        if amount < 50:
            raise ValueError
    except (ValueError, TypeError):
        await update.message.reply_text("❌ ቢያንስ 50 ብር ያስገቡ።")
        return DEPOSIT_AMOUNT

    context.user_data["deposit_amount"] = amount
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📱 Telebirr", callback_data="deposit_telebirr")],
        [InlineKeyboardButton("🏦 CBE", callback_data="deposit_cbe")],
        [InlineKeyboardButton("🏛️ Bank", callback_data="deposit_bank")]
    ])
    await update.message.reply_text("የትኛውን የክፍያ ዘዴ ተጠቅመዋል?", reply_markup=keyboard)
    return DEPOSIT_METHOD


async def choose_deposit_method(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    method = query.data.replace("deposit_", "")
    context.user_data["deposit_method"] = method
    await query.message.reply_text("📸 እባክዎ የክፍያ ደረሰኝ Screenshot ይላኩ።")
    return DEPOSIT_PROOF


async def receive_deposit_proof(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("❌ Screenshot በፎቶ ይላኩ።")
        return DEPOSIT_PROOF

    user_id = update.effective_user.id
    amount = context.user_data["deposit_amount"]
    method = context.user_data["deposit_method"]
    proof_id = update.message.photo[-1].file_id

    cursor = db.execute(
        "INSERT INTO deposit_requests (user_id, amount, method, proof_file_id) VALUES (?, ?, ?, ?)",
        (user_id, amount, method, proof_id)
    )
    db.commit()
    request_id = cursor.lastrowid

    admin_id = int(os.getenv("ADMIN_ID", "0"))
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Approve", callback_data=f"deposit_approve_{request_id}"),
            InlineKeyboardButton("❌ Reject", callback_data=f"deposit_reject_{request_id}")
        ]
    ])
    player = db.execute("SELECT name FROM players WHERE user_id=?", (user_id,)).fetchone()
    player_name = player[0] if player else str(user_id)

    await context.bot.send_photo(
        chat_id=admin_id,
        photo=proof_id,
        caption=f"💰 Deposit Request #{request_id}\\n👤 {player_name}\\n🆔 {user_id}\\n💵 {amount} ብር\\n💳 {method}",
        reply_markup=keyboard
    )
    await update.message.reply_text("✅ የDeposit ጥያቄዎ ለAdmin ተልኳል። ከተፈቀደ በኋላ Wallet ይጨምራል።")
    context.user_data.pop("deposit_amount", None)
    context.user_data.pop("deposit_method", None)
    return ConversationHandler.END


async def deposit_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != int(os.getenv("ADMIN_ID", "0")):
        await query.message.reply_text("❌ Admin ብቻ ነው።")
        return

    action, request_id = query.data.split("_")[-2:]
    request = db.execute(
        "SELECT user_id, amount, status FROM deposit_requests WHERE id=?",
        (int(request_id),)
    ).fetchone()

    if not request or request[2] != "pending":
        await query.message.reply_text("⚠️ ይህ ጥያቄ ቀድሞ ተወስኗል ወይም አልተገኘም።")
        return

    user_id, amount, status = request
    if action == "approve":
        db.execute("INSERT OR IGNORE INTO wallets (user_id) VALUES (?)", (user_id,))
        db.execute(
            "UPDATE wallets SET balance=balance+?, income=income+? WHERE user_id=?",
            (amount, amount, user_id)
        )
        db.execute("UPDATE deposit_requests SET status='approved' WHERE id=?", (int(request_id),))
        db.commit()
        await context.bot.send_message(user_id, f"✅ {amount} ብር Deposit ተፈቅዷል። Wallet ተጨምሯል።")
        await query.message.reply_text(f"✅ Deposit #{request_id} approved.")
    else:
        db.execute("UPDATE deposit_requests SET status='rejected' WHERE id=?", (int(request_id),))
        db.commit()
        await context.bot.send_message(user_id, f"❌ {amount} ብር Deposit ጥያቄ አልተፈቀደም። Admin ያነጋግሩ።")
        await query.message.reply_text(f"❌ Deposit #{request_id} rejected.")


async def withdraw_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text("📤 ማውጣት የሚፈልጉትን ብር መጠን ያስገቡ።\\nMinimum: 100 ብር")
    return WITHDRAW_AMOUNT


async def receive_withdraw_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        amount = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("❌ ትክክለኛ የብር ቁጥር ያስገቡ።")
        return WITHDRAW_AMOUNT

    if amount < 100:
        await update.message.reply_text("❌ ዝቅተኛው Withdraw 100 ብር ነው።")
        return WITHDRAW_AMOUNT

    user_id = update.effective_user.id
    row = db.execute(
        "SELECT balance FROM wallets WHERE user_id=?", (user_id,)
    ).fetchone()
    balance = row[0] if row else 0

    pending = db.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM withdraw_requests WHERE user_id=? AND status='pending'",
        (user_id,)
    ).fetchone()[0]

    available = balance - pending
    if amount > available:
        await update.message.reply_text(
            f"❌ በቂ ቀሪ ሂሳብ የለም።\\n"
            f"💰 ሊጠቀሙበት የሚችሉት: {available} ብር"
        )
        return WITHDRAW_AMOUNT

    context.user_data["withdraw_amount"] = amount
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📱 Telebirr", callback_data="withdraw_telebirr")],
        [InlineKeyboardButton("🏦 CBE", callback_data="withdraw_cbe")],
        [InlineKeyboardButton("🏛️ Bank", callback_data="withdraw_bank")]
    ])
    await update.message.reply_text("የገንዘብ መቀበያ ዘዴ ይምረጡ፦", reply_markup=keyboard)
    return WITHDRAW_METHOD


async def choose_withdraw_method(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    method = query.data.replace("withdraw_", "")
    context.user_data["withdraw_method"] = method
    await query.message.reply_text(
        "📱 የTelebirr ስልክ ወይም የCBE/Bank አካውንት ቁጥር ያስገቡ፦"
    )
    return WITHDRAW_ACCOUNT


async def receive_withdraw_account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    account = update.message.text.strip()
    if len(account) < 5:
        await update.message.reply_text("❌ ትክክለኛ የስልክ ወይም የአካውንት ቁጥር ያስገቡ።")
        return WITHDRAW_ACCOUNT

    user_id = update.effective_user.id
    amount = context.user_data.get("withdraw_amount")
    method = context.user_data.get("withdraw_method")

    if not amount or not method:
        await update.message.reply_text("❌ ጥያቄው ተቋርጧል። እንደገና ይጀምሩ።")
        context.user_data.clear()
        return ConversationHandler.END

    pending = db.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM withdraw_requests WHERE user_id=? AND status='pending'",
        (user_id,)
    ).fetchone()[0]
    balance_row = db.execute(
        "SELECT balance FROM wallets WHERE user_id=?", (user_id,)
    ).fetchone()
    balance = balance_row[0] if balance_row else 0

    if amount > balance - pending:
        await update.message.reply_text("❌ ቀሪ ሂሳብዎ ተቀይሯል። እባክዎ እንደገና ይጀምሩ።")
        context.user_data.clear()
        return ConversationHandler.END

    cur = db.execute(
        "INSERT INTO withdraw_requests (user_id, amount, method, account) VALUES (?, ?, ?, ?)",
        (user_id, amount, method, account)
    )
    request_id = cur.lastrowid
    db.commit()

    admin_id = int(os.getenv("ADMIN_ID", "0"))
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Paid", callback_data=f"withdraw_paid_{request_id}"),
            InlineKeyboardButton("❌ Reject", callback_data=f"withdraw_reject_{request_id}")
        ]
    ])
    await context.bot.send_message(
        admin_id,
        f"📤 Withdraw Request #{request_id}\\n"
        f"👤 User ID: {user_id}\\n"
        f"💵 Amount: {amount} ብር\\n"
        f"💳 Method: {method.upper()}\\n"
        f"🏦 Account: {account}",
        reply_markup=keyboard
    )
    await update.message.reply_text(
        f"✅ Withdraw #{request_id} ጥያቄዎ ተልኳል።\\n"
        "Admin ክፍያውን ካረጋገጠ በኋላ መልዕክት ይደርስዎታል።"
    )
    context.user_data.clear()
    return ConversationHandler.END


async def withdraw_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    admin_id = int(os.getenv("ADMIN_ID", "0"))
    if query.from_user.id != admin_id:
        await query.answer("Admin ብቻ ነው።", show_alert=True)
        return

    action, request_id = query.data.replace("withdraw_", "").split("_")
    request_id = int(request_id)

    db.execute("BEGIN IMMEDIATE")
    row = db.execute(
        "SELECT user_id, amount, status FROM withdraw_requests WHERE id=?",
        (request_id,)
    ).fetchone()

    if not row or row[2] != "pending":
        db.rollback()
        await query.message.reply_text("❌ ጥያቄው ቀድሞ ተ处理 ተደርጓል ወይም አልተገኘም።")
        return

    user_id, amount, status = row

    if action == "paid":
        wallet = db.execute(
            "SELECT balance FROM wallets WHERE user_id=?", (user_id,)
        ).fetchone()
        if not wallet or wallet[0] < amount:
            db.rollback()
            await query.message.reply_text("❌ Wallet ቀሪ ሂሳብ በቂ አይደለም። ጥያቄው Pending እንደቀጠለ ነው።")
            return

        db.execute(
            "UPDATE wallets SET balance=balance-? WHERE user_id=?",
            (amount, user_id)
        )
        db.execute(
            "UPDATE withdraw_requests SET status='paid' WHERE id=? AND status='pending'",
            (request_id,)
        )
        db.commit()

        await context.bot.send_message(
            user_id,
            f"✅ Withdraw #{request_id} ተፈጽሟል።\\n"
            f"💵 {amount} ብር ወደ አካውንትዎ ተልኳል።"
        )
        await query.edit_message_text(f"✅ Withdraw #{request_id} PAID — {amount} ብር")

    elif action == "reject":
        db.execute(
            "UPDATE withdraw_requests SET status='rejected' WHERE id=? AND status='pending'",
            (request_id,)
        )
        db.commit()
        await context.bot.send_message(
            user_id,
            f"❌ Withdraw #{request_id} ጥያቄ አልተፈቀደም። Admin ያነጋግሩ።"
        )
        await query.edit_message_text(f"❌ Withdraw #{request_id} REJECTED")


async def register(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    await update.callback_query.message.reply_text("📝 ሙሉ ስምዎን ያስገቡ፦")
    return NAME

async def get_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["name"] = update.message.text.strip()
    keyboard = [[KeyboardButton("📱 ስልኬን አጋራ", request_contact=True)]]
    await update.message.reply_text("📱 ስልክ ቁጥርዎን ያስገቡ ወይም ስልኬን አጋራ ይጫኑ።",
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True))
    return PHONE

async def get_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    phone = update.message.contact.phone_number if update.message.contact else update.message.text.strip()
    if update.message.contact and update.message.contact.user_id != update.effective_user.id:
        await update.message.reply_text("❌ እባክዎ የራስዎን ስልክ ቁጥር ያጋሩ።")
        return PHONE
    name = context.user_data["name"]
    db.execute("INSERT OR REPLACE INTO players VALUES (?, ?, ?)", (update.effective_user.id, name, phone))
    db.commit()
    await update.message.reply_text(f"✅ ምዝገባዎ ተሳክቷል!\n👤 ስም: {name}\n📱 ስልክ: {phone}", reply_markup=menu())
    return ConversationHandler.END

async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    player = db.execute("SELECT name, phone FROM players WHERE user_id=?", (query.from_user.id,)).fetchone()
    message = f"👤 ፕሮፋይል\nስም: {player[0]}\nስልክ: {player[1]}" if player else "❌ ገና አልተመዘገቡም።"
    await query.message.reply_text(message, reply_markup=menu())

def make_bingo_card():
    columns = [
        random.sample(range(1, 16), 5),
        random.sample(range(16, 31), 5),
        random.sample(range(31, 46), 5),
        random.sample(range(46, 61), 5),
        random.sample(range(61, 76), 5),
    ]
    columns[2][2] = "⭐FREE"
    lines = ["🔵 B   🟡 I   🟢 N   🔴 G   🟣 O"]
    for row in range(5):
        lines.append(" ".join(f"{str(columns[col][row]):>4}" for col in range(5)))
    return "\n".join(lines), columns


async def card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    player = db.execute(
        "SELECT user_id FROM players WHERE user_id=?", (user_id,)
    ).fetchone()
    if not player:
        await query.message.reply_text("❌ መጀመሪያ መመዝገብ አለብዎት።")
        return ConversationHandler.END

    existing = db.execute(
        "SELECT card_number FROM cards WHERE user_id=? ORDER BY card_number",
        (user_id,)
    ).fetchall()

    if existing:
        for (card_number,) in existing:
            saved = db.execute(
                "SELECT grid FROM bingo_grids WHERE card_number=?",
                (card_number,)
            ).fetchone()

            if saved:
                columns = json.loads(saved[0])
                lines = ["🔵 B   🟡 I   🟢 N   🔴 G   🟣 O"]
                for row in range(5):
                    lines.append(" ".join(
                        f"{str(columns[col][row]):>4}" for col in range(5)
                    ))
                await query.message.reply_text(
                    f"🎱 ካርቴላ {card_number}\n" + "\n".join(lines)
                )
            else:
                await query.message.reply_text(
                    f"⚠️ ካርቴላ {card_number} አለ፤ ግን የቀድሞ ካርዱ ቁጥሮች አልተቀመጡም።"
                )

    count = len(existing)
    if count >= 2:
        await query.message.reply_text("❌ ከ2 ካርቴላ በላይ መያዝ አይቻልም።")
        return ConversationHandler.END

    if not context.bot_data.get("card_selection_open", False):
        await query.message.reply_text("⏰ የካርቴላ ምርጫ ጊዜ ተዘግቷል።")
        return ConversationHandler.END

    await query.message.reply_text(
        "🃏 ከ1–400 የሚፈልጉትን የካርቴላ ቁጥር ያስገቡ።"
    )
    return CARD_NUMBER


async def choose_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not context.bot_data.get("card_selection_open", False):
        await update.message.reply_text("⏰ የካርቴላ ምርጫ ጊዜ ተዘግቷል።")
        return ConversationHandler.END

    try:
        number = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("❌ ቁጥር ብቻ ያስገቡ፤ ከ1–400።")
        return CARD_NUMBER

    if not 1 <= number <= 400:
        await update.message.reply_text("❌ ከ1–400 መካከል ያለ ቁጥር ያስገቡ።")
        return CARD_NUMBER

    count = db.execute(
        "SELECT COUNT(*) FROM cards WHERE user_id=?", (user_id,)
    ).fetchone()[0]
    if count >= 2:
        await update.message.reply_text("❌ እስከ2 ካርቴላ ብቻ መያዝ ይቻላል።")
        return ConversationHandler.END

    try:
        db.execute(
            "INSERT INTO cards (card_number, user_id) VALUES (?, ?)",
            (number, user_id)
        )
        db.commit()
    except sqlite3.IntegrityError:
        await update.message.reply_text(
            "❌ ይህ የካርቴላ ቁጥር ተይዟል። ሌላ ቁጥር ይምረጡ።"
        )
        return CARD_NUMBER

    count += 1
    bingo_card, columns = make_bingo_card()
    db.execute(
        "INSERT INTO bingo_grids (card_number, grid) VALUES (?, ?)",
        (number, json.dumps(columns))
    )
    db.commit()
    bingo_card = "\n".join(
        ["🔵 B   🟡 I   🟢 N   🔴 G   🟣 O"] +
        [" ".join(f"{str(columns[col][row]):>4}" for col in range(5))
         for row in range(5)]
    )
    await update.message.reply_text(
        f"✅ ካርቴላ {number} ተመዝግቧል።\n"
        f"📊 የያዙት ካርቴላ: {count}/2\n\n"
        f"🎱 የእርስዎ Bingo Card:\n{bingo_card}",
        reply_markup=menu()
    )
    return ConversationHandler.END

async def contact_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text("📞 ለSupport የሚልኩትን መልዕክት እዚህ ይጻፉ።\nለመሰረዝ /cancel ይጫኑ።")
    return SUPPORT_MESSAGE


async def receive_support_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    admin_id = int(os.getenv("ADMIN_ID", "0"))
    user = update.effective_user
    message = update.message.text
    if not admin_id:
        await update.message.reply_text("❌ Support አልተዘጋጀም።")
        return ConversationHandler.END
    await context.bot.send_message(
        chat_id=admin_id,
        text=f"📩 አዲስ Support መልዕክት!\\n👤 {user.full_name}\\n🆔 {user.id}\\n\\n{message}"
    )
    await update.message.reply_text("✅ መልዕክትዎ ለAdmin ተልኳል።", reply_markup=menu())
    return ConversationHandler.END


async def support_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    admin_id = int(os.getenv("ADMIN_ID", "0"))
    if update.effective_user.id != admin_id:
        await update.message.reply_text("❌ Admin ብቻ ነው።")
        return
    if len(context.args) < 2:
        await update.message.reply_text(
            "አጠቃቀም:\n/reply USER_ID መልዕክት"
        )
        return
    try:
        user_id = int(context.args[0])
        message = " ".join(context.args[1:])
        await context.bot.send_message(
            chat_id=user_id,
            text=f"📩 ከDemea Bingo Support:\n\n{message}"
        )
        await update.message.reply_text("✅ መልስዎ ተልኳል።")
    except Exception as e:
        await update.message.reply_text(f"❌ መላክ አልተቻለም: {e}")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("ምዝገባው ተሰርዟል።", reply_markup=menu())
    return ConversationHandler.END


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print("ADMIN COMMAND RECEIVED:", update.effective_user.id)
    admin_id = int(os.getenv("ADMIN_ID", "0"))
    if update.effective_user.id != admin_id:
        await update.message.reply_text("❌ ይህ የAdmin ብቻ ነው።")
        return
    count = db.execute("SELECT COUNT(*) FROM players").fetchone()[0]
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("👥 የተጫዋቾች ዝርዝር", callback_data="admin_players")],
        [InlineKeyboardButton("🎮 ጨዋታ ጀምር", callback_data="start_game")],
        [InlineKeyboardButton("🎱 ቁጥር አውጣ", callback_data="draw_number")]
    ])
    await update.message.reply_text(
        f"👑 Demea Bingo Admin Panel\n👥 ጠቅላላ ተጫዋቾች: {count}",
        reply_markup=keyboard
    )

async def notify_all_players(context, message):
    players = db.execute("SELECT user_id FROM players").fetchall()
    for (player_id,) in players:
        try:
            await context.bot.send_message(chat_id=player_id, text=message)
        except Exception as e:
            print(f"Player notification failed: {player_id}: {e}")


async def close_card_selection(context, chat_id):
    await asyncio.sleep(30)
    context.bot_data["card_selection_open"] = False
    context.bot_data["game_active"] = True

    message = (
        "⏰ 30 ሰከንድ አብቅቷል! የካርቴላ ምርጫ ተዘግቷል።\\n"
        "🎮 ጨዋታው ተጀምሯል።"
    )
    await context.bot.send_message(chat_id=chat_id, text=message)
    await notify_all_players(context, message)


async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != int(os.getenv("ADMIN_ID", "0")):
        await query.message.reply_text("❌ Admin ብቻ ነው።")
        return

    global called_numbers
    called_numbers.clear()
    context.bot_data["game_winners"] = set()
    context.bot_data["card_selection_open"] = True
    context.bot_data["game_active"] = False

    message = (
        "🎮 አዲስ የቢንጎ ጨዋታ ተዘጋጅቷል!\\n"
        "⏳ ካርቴላ 1–400 ለመምረጥ 30 ሰከንድ ብቻ አለዎት።"
    )
    await query.message.reply_text(message)
    await notify_all_players(context, message)

    asyncio.create_task(
        close_card_selection(context, query.message.chat_id)
    )


def find_bingo_winners():
    winners = []
    called = set(called_numbers)

    rows = db.execute("""
        SELECT cards.user_id, cards.card_number, bingo_grids.grid
        FROM cards
        JOIN bingo_grids ON cards.card_number = bingo_grids.card_number
    """).fetchall()

    for user_id, card_number, grid_text in rows:
        columns = json.loads(grid_text)

        lines = []

        for r in range(5):
            lines.append([columns[c][r] for c in range(5)])

        for c in range(5):
            lines.append(columns[c])

        lines.append([columns[i][i] for i in range(5)])
        lines.append([columns[i][4-i] for i in range(5)])

        for line in lines:
            if all(value == "⭐FREE" or value in called for value in line):
                winners.append((user_id, card_number))
                break

    return winners


async def draw_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != int(os.getenv("ADMIN_ID", "0")):
        await query.message.reply_text("❌ Admin ብቻ ነው።")
        return
    if not context.bot_data.get("game_active", False):
        await query.message.reply_text("⚠️ መጀመሪያ 🎮 ጨዋታ ጀምር የሚለውን ይጫኑ።")
        return
    remaining = [n for n in range(1, 76) if n not in called_numbers]
    if not remaining:
        await query.message.reply_text("🏁 ሁሉም 75 ቁጥሮች ወጥተዋል!")
        return
    number = random.choice(remaining)
    called_numbers.append(number)

    called = set(called_numbers)
    cards = db.execute("""
        SELECT cards.user_id, cards.card_number, bingo_grids.grid
        FROM cards
        JOIN bingo_grids ON cards.card_number = bingo_grids.card_number
    """).fetchall()

    for player_id, card_number, grid_text in cards:
        columns = json.loads(grid_text)
        lines = ["🔵 B   🟡 I   🟢 N   🔴 G   🟣 O"]
        for r in range(5):
            row = []
            for c in range(5):
                value = columns[c][r]
                if value == "⭐FREE":
                    cell = "⭐FREE"
                elif value in called:
                    cell = f"✅{value}"
                else:
                    cell = str(value)
                row.append(f"{cell:>6}")
            lines.append(" ".join(row))

        try:
            await context.bot.send_message(
                chat_id=player_id,
                text=f"🎱 ካርቴላ {card_number} የተዘመነ ካርድ:\n" + "\n".join(lines)
            )
        except Exception:
            pass

    winners = find_bingo_winners()
    notified = context.bot_data.setdefault("game_winners", set())

    for user_id, card_number in winners:
        if card_number not in notified:
            notified.add(card_number)
            try:
                await context.bot.send_message(
                    chat_id=user_id,
                    text=f"🏆 እንኳን ደስ አለዎት! ካርቴላ {card_number} አሸንፏል! 🎉"
                )
            except Exception:
                pass
            await query.message.reply_text(
                f"🏆 አሸናፊ ተገኝቷል! ካርቴላ {card_number}"
            )
    letter = "BINGO"[(number - 1) // 15]

    if winners:
        context.bot_data["game_active"] = False
        status = "🏁 ጨዋታው ተጠናቋል! አሸናፊ ተገኝቷል።"
        keyboard = None
    elif len(called_numbers) == 75:
        context.bot_data["game_active"] = False
        status = "🏁 ሁሉም 75 ቁጥሮች ወጥተዋል። ጨዋታው ተጠናቋል።"
        keyboard = None
    else:
        status = "🎮 ጨዋታው ቀጥሏል።"
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("🎱 ቀጣይ ቁጥር አውጣ", callback_data="draw_number")]
        ])

    await query.message.reply_text(
        f"🎱 የወጣው ቁጥር: {letter}-{number}\n"
        f"📊 የወጡ ቁጥሮች: {len(called_numbers)}/75\n"
        f"{status}",
        reply_markup=keyboard
    )

async def admin_players(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != int(os.getenv("ADMIN_ID", "0")):
        await query.message.reply_text("❌ Admin ብቻ ነው።")
        return
    rows = db.execute("SELECT name, phone FROM players ORDER BY name").fetchall()
    if not rows:
        message = "👥 ገና ተጫዋች የለም።"
    else:
        message = "👥 የተጫዋቾች ዝርዝር\n" + "\n".join(
            f"{i}. {name} — {phone}" for i, (name, phone) in enumerate(rows, 1)
        )
    await query.message.reply_text(message)



api_runner = None

async def start_api_server(application):
    global api_runner

    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("PORT", os.getenv("API_PORT", "8080")))

    api_runner = web.AppRunner(create_api_app(application.bot))
    await api_runner.setup()

    site = web.TCPSite(api_runner, host, port)
    await site.start()

    print(f"Reche Bingo API is running on {host}:{port}")

async def stop_api_server(application):
    global api_runner

    if api_runner is not None:
        await api_runner.cleanup()
        api_runner = None
        print("Reche Bingo API stopped.")


def main():
    if not TOKEN:
        raise ValueError("BOT_TOKEN በ .env ውስጥ አልተገኘም!")
    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(start_api_server)
        .post_shutdown(stop_api_server)
        .build()
    )
    registration = ConversationHandler(
        entry_points=[CallbackQueryHandler(register, pattern="^register$")],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_name)],
            PHONE: [MessageHandler(filters.CONTACT, get_phone),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, get_phone)]
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("reply", support_reply))
    app.add_handler(CallbackQueryHandler(admin_players, pattern="^admin_players$"))
    app.add_handler(CallbackQueryHandler(start_game, pattern="^start_game$"))
    app.add_handler(CallbackQueryHandler(draw_number, pattern="^draw_number$"))
    support_flow = ConversationHandler(
        entry_points=[CallbackQueryHandler(contact_support, pattern="^contact_support$")],
        states={
            SUPPORT_MESSAGE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_support_message)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    app.add_handler(support_flow)

    app.add_handler(registration)
    app.add_handler(CallbackQueryHandler(profile, pattern="^profile$"))
    app.add_handler(CallbackQueryHandler(wallet, pattern="^wallet$"))
    deposit_flow = ConversationHandler(
        entry_points=[CallbackQueryHandler(demo_deposit, pattern="^demo_deposit$")],
        states={
            DEPOSIT_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_deposit_amount)
            ],
            DEPOSIT_METHOD: [
                CallbackQueryHandler(choose_deposit_method, pattern="^deposit_(telebirr|cbe|bank)$")
            ],
            DEPOSIT_PROOF: [
                MessageHandler(filters.PHOTO, receive_deposit_proof)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    app.add_handler(deposit_flow)
    app.add_handler(CallbackQueryHandler(
        deposit_decision, pattern="^deposit_(approve|reject)_\\d+$"
    ))
    withdraw_flow = ConversationHandler(
        entry_points=[CallbackQueryHandler(withdraw_start, pattern="^withdraw_start$")],
        states={
            WITHDRAW_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_withdraw_amount)
            ],
            WITHDRAW_METHOD: [
                CallbackQueryHandler(choose_withdraw_method, pattern="^withdraw_(telebirr|cbe|bank)$")
            ],
            WITHDRAW_ACCOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_withdraw_account)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    app.add_handler(withdraw_flow)
    app.add_handler(CallbackQueryHandler(
        withdraw_decision, pattern="^withdraw_(paid|reject)_\\d+$"
    ))
    card_selection = ConversationHandler(
        entry_points=[CallbackQueryHandler(card, pattern="^card$")],
        states={
            CARD_NUMBER: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, choose_card)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel)]
    )
    app.add_handler(card_selection)
    print("Demea Bingo Bot is running!")
    app.run_polling()

if __name__ == "__main__":
    main()