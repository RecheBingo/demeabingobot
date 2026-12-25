import os
import sqlite3
from pathlib import Path

from aiohttp import web
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from webapp_auth import verify_telegram_init_data

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
DB_PATH = Path(os.getenv("DATABASE_PATH", str(BASE_DIR / "players.db")))
WEBAPP_ORIGIN = os.getenv("WEBAPP_ORIGIN", "")

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn

@web.middleware
async def security_middleware(request, handler):
    if request.method == "OPTIONS":
        response = web.Response(status=204)
    elif request.path == "/health":
        response = web.json_response({"status": "ok"})
    else:
        init_data = request.headers.get("Authorization", "")
        if init_data.startswith("tma "):
            init_data = init_data[4:]

        user = verify_telegram_init_data(init_data)
        if not user:
            response = web.json_response({"error": "Unauthorized"}, status=401)
        else:
            request["telegram_user"] = user
            response = await handler(request)

    origin = request.headers.get("Origin")
    if origin == WEBAPP_ORIGIN and WEBAPP_ORIGIN:
        response.headers["Access-Control-Allow-Origin"] = WEBAPP_ORIGIN
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"

    return response

async def me(request):
    user_id = int(request["telegram_user"]["id"])

    with get_db() as conn:
        player = conn.execute(
            "SELECT name, phone FROM players WHERE user_id=?", (user_id,)
        ).fetchone()
        wallet = conn.execute(
            "SELECT balance, income, bonus FROM wallets WHERE user_id=?", (user_id,)
        ).fetchone()

    return web.json_response({
        "user": {
            "id": user_id,
            "name": player["name"] if player else None
        },
        "wallet": {
            "balance": wallet["balance"] if wallet else 0,
            "income": wallet["income"] if wallet else 0,
            "bonus": wallet["bonus"] if wallet else 0
        }
    })

async def notify_admin(request, message, keyboard):
    bot = request.app.get("telegram_bot")
    admin_id = int(os.getenv("ADMIN_ID", "0"))

    if not bot or not admin_id:
        raise RuntimeError("Telegram Admin notification is not configured")

    await bot.send_message(
        chat_id=admin_id,
        text=message,
        reply_markup=keyboard
    )

async def create_deposit(request):
    user_id = int(request["telegram_user"]["id"])

    try:
        data = await request.json()
        amount = int(data.get("amount", 0))
        method = str(data.get("method", "")).lower().strip()
        reference = str(data.get("reference", "")).strip()[:200]
    except (ValueError, TypeError):
        return web.json_response({"error": "Invalid request"}, status=400)

    if amount < 50:
        return web.json_response({"error": "Minimum deposit is 50 Birr"}, status=400)

    if method not in ("telebirr", "cbe", "bank"):
        return web.json_response({"error": "Invalid payment method"}, status=400)

    with get_db() as conn:
        player = conn.execute(
            "SELECT name FROM players WHERE user_id=?", (user_id,)
        ).fetchone()

        if not player:
            return web.json_response({"error": "Register through the Telegram bot first"}, status=403)

        columns = [r["name"] for r in conn.execute("PRAGMA table_info(deposit_requests)")]

        if "reference" not in columns:
            conn.execute("ALTER TABLE deposit_requests ADD COLUMN reference TEXT")

        cur = conn.execute(
            """INSERT INTO deposit_requests
               (user_id, amount, method, reference, status)
               VALUES (?, ?, ?, ?, 'pending')""",
            (user_id, amount, method, reference)
        )
        request_id = cur.lastrowid

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Approve", callback_data=f"deposit_approve_{request_id}"),
        InlineKeyboardButton("❌ Reject", callback_data=f"deposit_reject_{request_id}")
    ]])

    try:
        await notify_admin(
            request,
            f"🌐 Website Deposit Request #{request_id}\n"
            f"👤 {player['name']}\n🆔 {user_id}\n"
            f"💵 {amount} Birr\n💳 {method.upper()}\n"
            f"Reference: {reference or 'Not provided'}",
            keyboard
        )
    except Exception:
        with get_db() as conn:
            conn.execute(
                "UPDATE deposit_requests SET status='notification_failed' WHERE id=? AND status='pending'",
                (request_id,)
            )
        return web.json_response({"error": "Admin notification failed. Contact support."}, status=503)

    return web.json_response({"ok": True, "request_id": request_id})

async def create_withdrawal(request):
    user_id = int(request["telegram_user"]["id"])

    try:
        data = await request.json()
        amount = int(data.get("amount", 0))
        method = str(data.get("method", "")).lower().strip()
        account = str(data.get("account", "")).strip()[:100]
    except (ValueError, TypeError):
        return web.json_response({"error": "Invalid request"}, status=400)

    if amount < 100:
        return web.json_response({"error": "Minimum withdrawal is 100 Birr"}, status=400)

    if method not in ("telebirr", "cbe", "bank") or len(account) < 5:
        return web.json_response({"error": "Invalid method or account"}, status=400)

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")

        player = conn.execute(
            "SELECT name FROM players WHERE user_id=?", (user_id,)
        ).fetchone()

        if not player:
            conn.rollback()
            return web.json_response({"error": "Register through the Telegram bot first"}, status=403)

        wallet = conn.execute(
            "SELECT balance FROM wallets WHERE user_id=?", (user_id,)
        ).fetchone()

        balance = wallet["balance"] if wallet else 0

        pending = conn.execute(
            """SELECT COALESCE(SUM(amount), 0) AS total
               FROM withdraw_requests WHERE user_id=? AND status='pending'""",
            (user_id,)
        ).fetchone()["total"]

        if amount > balance - pending:
            conn.rollback()
            return web.json_response({"error": "Insufficient available balance"}, status=400)

        cur = conn.execute(
            """INSERT INTO withdraw_requests
               (user_id, amount, method, account, status)
               VALUES (?, ?, ?, ?, 'pending')""",
            (user_id, amount, method, account)
        )
        request_id = cur.lastrowid
        conn.commit()

    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Paid", callback_data=f"withdraw_paid_{request_id}"),
        InlineKeyboardButton("❌ Reject", callback_data=f"withdraw_reject_{request_id}")
    ]])

    try:
        await notify_admin(
            request,
            f"🌐 Website Withdrawal Request #{request_id}\n"
            f"👤 {player['name']}\n🆔 {user_id}\n"
            f"💵 {amount} Birr\n💳 {method.upper()}\n"
            f"🏦 Account: {account}",
            keyboard
        )
    except Exception:
        return web.json_response({
            "ok": True,
            "request_id": request_id,
            "notification": "failed",
            "message": "Request saved. Admin notification failed; contact support."
        }, status=202)

    return web.json_response({"ok": True, "request_id": request_id})

def create_api_app(telegram_bot=None):
    app = web.Application(middlewares=[security_middleware])
    app["telegram_bot"] = telegram_bot

    app.router.add_get("/health", lambda request: web.json_response({"status": "ok"}))
    app.router.add_get("/api/me", me)
    app.router.add_post("/api/deposits", create_deposit)
    app.router.add_post("/api/withdrawals", create_withdrawal)

    return app
