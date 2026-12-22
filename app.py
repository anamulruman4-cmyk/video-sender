import os
import sys
import json
import time
import asyncio
import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from aiohttp import web
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = [
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()
]
PORT = int(os.getenv("PORT", "10000"))

if not BOT_TOKEN:
    print("ERROR: BOT_TOKEN environment variable is missing! Set it in Render Dashboard or .env")
    sys.exit(1)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("VideoSenderBot")

DATA_DIR = Path(__file__).parent.resolve() / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "videos.db"


# -------------------- Database --------------------
def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                joined_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id TEXT NOT NULL,
                file_unique_id TEXT,
                title TEXT,
                caption TEXT,
                category TEXT DEFAULT 'General',
                added_by INTEGER,
                created_at TEXT
            )
        """)
        conn.commit()


def register_user(user: types.User):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, username, first_name, joined_at) VALUES (?, ?, ?, ?)",
            (user.id, user.username or "", user.first_name or "", datetime.utcnow().isoformat()),
        )
        conn.commit()


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def add_video(file_id: str, file_unique_id: str, title: str, caption: str, added_by: int):
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            "INSERT INTO videos (file_id, file_unique_id, title, caption, added_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (file_id, file_unique_id, title, caption, added_by, datetime.utcnow().isoformat()),
        )
        conn.commit()
        return cur.lastrowid


def get_video(video_id: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()


def list_videos(limit: int = 20, offset: int = 0):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            "SELECT * FROM videos ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()


def count_videos() -> int:
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]


def count_users() -> int:
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def delete_video_by_id(video_id: int) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))
        conn.commit()
        return cur.rowcount > 0


# -------------------- Bot & Dispatcher --------------------
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


def main_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🎬 All Videos", callback_data="list_0"),
            InlineKeyboardButton(text="🎲 Random Video", callback_data="random_video"),
        ],
        [
            InlineKeyboardButton(text="📊 Stats", callback_data="stats"),
            InlineKeyboardButton(text="❓ Help", callback_data="help"),
        ],
    ])


# -------------------- Handlers --------------------
@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    register_user(message.from_user)
    text = (
        "👋 <b>স্বাগতম! আমি তোমার Video Sender Bot.</b>\n\n"
        "• যেকোনো ভিডিও দেখতে নিচের <b>All Videos</b> বা <b>Random Video</b> বাটনে চাপো।\n"
        "• অথবা <code>/get &lt;id&gt;</code> লিখে নির্দিষ্ট ভিডিও আনতে পারো।\n"
    )
    if is_admin(message.from_user.id):
        text += (
            "\n🛠 <b>Admin Commands:</b>\n"
            "• এই চ্যাটে সরাসরি যেকোনো <b>Video</b> পাঠালেই সেটি ডাটাবেসে সেভ হয়ে যাবে!\n"
            "• <code>/del &lt;id&gt;</code> — ভিডিও ডিলিট করতে\n"
            "• <code>/stats</code> — মোট ইউজার ও ভিডিও দেখতে"
        )
    await message.answer(text, reply_markup=main_keyboard())


@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "📖 <b>ব্যবহারের নিয়ম:</b>\n"
        "1. <b>All Videos</b> থেকে ভিডিও বেছে নাও।\n"
        "2. <code>/get 1</code> — আইডি দিয়ে ভিডিও আনতে।\n"
        "3. Admin হলে সরাসরি ভিডিও সেন্ড করলেই সেভ হবে।"
    )


@dp.message(Command("stats"))
async def cmd_stats(message: types.Message):
    await message.answer(
        f"📊 <b>Bot Stats</b>\n\n"
        f"• Total Users: <code>{count_users()}</code>\n"
        f"• Total Saved Videos: <code>{count_videos()}</code>"
    )


@dp.message(Command("get"))
async def cmd_get(message: types.Message):
    register_user(message.from_user)
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("ব্যবহার: <code>/get 1</code>")
        return
    vid = get_video(int(parts[1]))
    if not vid:
        await message.answer("❌ এই আইডির কোনো ভিডিও পাওয়া যায়নি।")
        return
    caption = vid["caption"] or f"🎬 <b>{vid['title']}</b> (ID: <code>#{vid['id']}</code>)"
    await message.answer_video(video=vid["file_id"], caption=caption)


@dp.message(Command("del"))
async def cmd_del(message: types.Message):
    if not is_admin(message.from_user.id):
        await message.answer("❌ এই কমান্ডটি শুধু Admin ব্যবহার করতে পারবে।")
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("ব্যবহার: <code>/del 1</code>")
        return
    ok = delete_video_by_id(int(parts[1]))
    await message.answer("✅ ভিডিও ডিলিট হয়েছে।" if ok else "❌ ভিডিও পাওয়া যায়নি।")


@dp.message(F.video)
async def handle_video_upload(message: types.Message):
    register_user(message.from_user)
    if not is_admin(message.from_user.id):
        await message.answer("⚠️ শুধু Admin নতুন ভিডিও আপলোড/সেভ করতে পারবে।")
        return

    video = message.video
    caption = message.caption or ""
    title = caption.split("\n")[0][:60] if caption else (video.file_name or f"Video_{int(time.time())}")
    vid_id = add_video(video.file_id, video.file_unique_id, title, caption, message.from_user.id)

    await message.reply(
        f"✅ <b>ভিডিও সেভ হয়েছে!</b>\n"
        f"• ID: <code>#{vid_id}</code>\n"
        f"• Title: <b>{title}</b>\n\n"
        f"যেকোনো ইউজার <code>/get {vid_id}</code> লিখলেই ভিডিওটি পাবে।"
    )


@dp.callback_query(F.data.startswith("list_"))
async def cb_list(call: types.CallbackQuery):
    offset = int(call.data.split("_")[1])
    limit = 8
    rows = list_videos(limit=limit, offset=offset)
    total = count_videos()

    if not rows:
        await call.answer("এখনো কোনো ভিডিও সেভ করা নেই!", show_alert=True)
        return

    buttons = []
    for r in rows:
        buttons.append([InlineKeyboardButton(text=f"▶️ #{r['id']} - {r['title'][:30]}", callback_data=f"send_{r['id']}")])

    nav = []
    if offset > 0:
        nav.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"list_{max(0, offset - limit)}"))
    if offset + limit < total:
        nav.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"list_{offset + limit}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton(text="🏠 Home", callback_data="home")])

    await call.message.edit_text(
        f"🎬 <b>Saved Videos</b> (Total: {total})",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("send_"))
async def cb_send(call: types.CallbackQuery):
    vid_id = int(call.data.split("_")[1])
    vid = get_video(vid_id)
    if not vid:
        await call.answer("ভিডিও পাওয়া যায়নি!", show_alert=True)
        return
    caption = vid["caption"] or f"🎬 <b>{vid['title']}</b> (ID: <code>#{vid['id']}</code>)"
    await call.message.answer_video(video=vid["file_id"], caption=caption)
    await call.answer("ভিডিও পাঠানো হচ্ছে...")


@dp.callback_query(F.data == "random_video")
async def cb_random(call: types.CallbackQuery):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        vid = conn.execute("SELECT * FROM videos ORDER BY RANDOM() LIMIT 1").fetchone()
    if not vid:
        await call.answer("কোনো ভিডিও পাওয়া যায়নি!", show_alert=True)
        return
    caption = vid["caption"] or f"🎲 <b>{vid['title']}</b> (ID: <code>#{vid['id']}</code>)"
    await call.message.answer_video(video=vid["file_id"], caption=caption)
    await call.answer()


@dp.callback_query(F.data == "stats")
async def cb_stats(call: types.CallbackQuery):
    await call.answer(f"Users: {count_users()} | Videos: {count_videos()}", show_alert=True)


@dp.callback_query(F.data == "help")
async def cb_help(call: types.CallbackQuery):
    await call.message.answer("যেকোনো ভিডিও দেখতে <b>All Videos</b> চাপো অথবা <code>/get &lt;id&gt;</code> লেখো।")
    await call.answer()


@dp.callback_query(F.data == "home")
async def cb_home(call: types.CallbackQuery):
    await call.message.edit_text("🏠 <b>Main Menu</b>", reply_markup=main_keyboard())
    await call.answer()


# -------------------- Render Health Check Server --------------------
async def health_handler(request):
    return web.Response(text="Video Sender Bot is running!", status=200)


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info(f"Health server running on port {PORT}")


async def main():
    init_db()
    await start_web_server()
    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("Starting Video Sender Bot polling...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
