import os
import sqlite3
import random
import json
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, ConversationHandler, ContextTypes, filters

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")

db = sqlite3.connect("players.db", check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS players (user_id INTEGER PRIMARY KEY, name TEXT, phone TEXT)")
db.commit()

called_numbers = []

NAME, PHONE = range(2)
CARD_NUMBER = 2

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
        [InlineKeyboardButton("👤 ፕሮፋይል", callback_data="profile")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🎯 እንኳን ወደ Demea Bingo በደህና መጡ!", reply_markup=menu())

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

    await query.message.reply_text(
        "🃏 ከ1–400 የሚፈልጉትን የካርቴላ ቁጥር ያስገቡ።"
    )
    return CARD_NUMBER


async def choose_card(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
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

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != int(os.getenv("ADMIN_ID", "0")):
        await query.message.reply_text("❌ Admin ብቻ ነው።")
        return
    await query.message.reply_text("🎮 የጨዋታ ማዘጋጃ ተከፍቷል። ቀጣይ የቢንጎ ቁጥሮችን እናስገባለን።")


async def draw_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.from_user.id != int(os.getenv("ADMIN_ID", "0")):
        await query.message.reply_text("❌ Admin ብቻ ነው።")
        return
    remaining = [n for n in range(1, 76) if n not in called_numbers]
    if not remaining:
        await query.message.reply_text("🏁 ሁሉም 75 ቁጥሮች ወጥተዋል!")
        return
    number = random.choice(remaining)
    called_numbers.append(number)
    letter = "BINGO"[(number - 1) // 15]
    await query.message.reply_text(
        f"🎱 የወጣው ቁጥር: {letter}-{number}\n"
        f"📊 የወጡ ቁጥሮች: {len(called_numbers)}/75",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🎱 ቀጣይ ቁጥር አውጣ", callback_data="draw_number")]
        ])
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

def main():
    if not TOKEN:
        raise ValueError("BOT_TOKEN በ .env ውስጥ አልተገኘም!")
    app = Application.builder().token(TOKEN).build()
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
    app.add_handler(CallbackQueryHandler(admin_players, pattern="^admin_players$"))
    app.add_handler(CallbackQueryHandler(start_game, pattern="^start_game$"))
    app.add_handler(CallbackQueryHandler(draw_number, pattern="^draw_number$"))
    app.add_handler(registration)
    app.add_handler(CallbackQueryHandler(profile, pattern="^profile$"))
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