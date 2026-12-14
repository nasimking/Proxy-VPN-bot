"""
👑 PREMIUM VPN STORE BOT – NM
Python 3.10+ | aiogram 3 | SQLite
সবকিছু Admin Panel থেকে নিয়ন্ত্রণযোগ্য – কোড এডিট করার দরকার নেই।
"""
import asyncio
import html
import logging
import os
import re
import socket
import time
from contextlib import suppress
from datetime import datetime
from zoneinfo import ZoneInfo

import aiosqlite
from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import (TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError,
                                TelegramRetryAfter)
from aiogram.methods import GetUpdates
from aiogram.enums import ParseMode
from aiogram.filters import BaseFilter, Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           InputMediaPhoto, KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove,
                           TelegramObject)
from aiogram.types.error_event import ErrorEvent

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vpnbot")

# ══════════════ ⚙️ CONFIG – এখানে সরাসরি পরিবর্তন করুন ══════════════
TOKEN = "8370865111:AAGAycyhgszXELffVLJ2xFmow_yoAEP4s4Q"   # BotFather থেকে পাওয়া Bot Token
ADMINS = {7232836383}                                      # Admin দের Telegram ID (একাধিক হলে কমা দিয়ে: {111, 222})
SUPPORT_CONTACT = "@your_support"                          # শুরুর Support (পরে Admin Panel থেকেও বদলানো যায়)
BOT_NAME = "💎 𝐏𝐑𝐄𝐌𝐈𝐔𝐌 𝐒𝐓𝐎𝐑𝐄 📦"                             # শুরুর বটের নাম (পরে Admin Panel থেকেও বদলানো যায়)
DB_PATH = "store.db"                                       # ডাটাবেস ফাইল
TIMEZONE = "Asia/Dhaka"
# ═══════════════════════════════════════════════════════════════════
TZ = ZoneInfo(TIMEZONE)

def make_session():
    """Telegram এর সাথে স্থিতিশীল সংযোগ: IPv4 ফোর্স (IPv6 এর ২০-৩০ সেকেন্ড দেরি এড়াতে) + পুরনো/মৃত কানেকশন দ্রুত বাদ।"""
    session = AiohttpSession(timeout=20)
    with suppress(Exception):
        session._connector_init.update(family=socket.AF_INET, keepalive_timeout=15, ttl_dns_cache=300)
    return session


class RetryMW(BaseRequestMiddleware):
    """নেটওয়ার্ক এরর/টাইমআউট হলে নতুন কানেকশনে অটো আবার চেষ্টা করে (সর্বোচ্চ ৩ বার)।"""
    async def __call__(self, make_request, bot, method):
        if isinstance(method, GetUpdates):
            return await make_request(bot, method)
        for i in range(3):
            try:
                return await make_request(bot, method)
            except TelegramNetworkError:
                if i == 2:
                    raise
                await asyncio.sleep(0.3)


bot = Bot(TOKEN, session=make_session())
bot.session.middleware(RetryMW())
BG = set()


def bg(aw):
    """ব্যাকগ্রাউন্ডে চালায় – ইউজারকে অপেক্ষা করায় না।"""
    async def _q():
        with suppress(Exception):
            await aw
    task = asyncio.create_task(_q())
    BG.add(task)
    task.add_done_callback(BG.discard)
dp = Dispatcher(storage=MemoryStorage())
DB: aiosqlite.Connection
LOCK = asyncio.Lock()


# ───────────────────────── Helpers ─────────────────────────
class Err(Exception):
    pass


def now():
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M")


def esc(x):
    return html.escape(str(x if x is not None else ""))


def money(x):
    return f"৳{float(x):,.2f}"


def num(s):
    s = (s or "").translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")).replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def is_admin(uid):
    return uid in ADMINS


def fancy(s):
    """A-Z, a-z, 0-9 কে 𝐁𝐨𝐥𝐝 Unicode ফন্টে রূপান্তর করে।"""
    out = []
    for ch in s:
        o = ord(ch)
        if 65 <= o <= 90:
            out.append(chr(0x1D400 + o - 65))
        elif 97 <= o <= 122:
            out.append(chr(0x1D41A + o - 97))
        elif 48 <= o <= 57:
            out.append(chr(0x1D7CE + o - 48))
        else:
            out.append(ch)
    return "".join(out)


_TOK = re.compile(r"(<[^>]*>|&#?\w+;)")


def fancy_html(text):
    """শুধু <b>…</b> এর ভেতরের লেখা স্টাইলিশ হবে; <code> (ক্রেডেনশিয়াল/লিংক) অপরিবর্তিত থাকবে।"""
    out, bold, code = [], 0, 0
    for tok in _TOK.split(text):
        if not tok:
            continue
        if tok.startswith("<"):
            m = re.match(r"</?\s*(\w+)", tok)
            tag = m.group(1).lower() if m else ""
            d = -1 if tok.startswith("</") else 1
            if tag in ("b", "strong"):
                bold = max(bold + d, 0)
            elif tag in ("code", "pre"):
                code = max(code + d, 0)
            out.append(tok)
        elif tok.startswith("&"):
            out.append(tok)
        else:
            out.append(fancy(tok) if bold and not code else tok)
    return "".join(out)


def auto_style(t):
    """বাটনের লেখা দেখে রঙ: danger=লাল, success=সবুজ, বাকি সব primary=নীল।"""
    u = t.upper()
    if "UNBAN" in u:
        return "success"
    if t.startswith(("⬅️", "❌", "🗑", "🚫", "➖")) or any(w in u for w in ("CANCEL", "REJECT", "DELETE", "BAN", "REFUND", "CLEAR")):
        return "danger"
    if t.startswith(("✅", "➕", "💰")) or any(w in u for w in ("CONFIRM", "APPROVE", "SEND", "BUY", "ADD ", "DEPOSIT", "COMPLETED")):
        return "success"
    return "primary"


def kb(*rows):
    out = []
    for r in rows:
        line = []
        for b in r:
            t, d = b[0], b[1]
            st = b[2] if len(b) > 2 else auto_style(t)
            kw = {"style": st} if st else {}   # Telegram রঙিন বাটন: primary / success / danger
            label = fancy(t.upper())
            if d.startswith("http"):
                line.append(InlineKeyboardButton(text=label, url=d, **kw))
            else:
                line.append(InlineKeyboardButton(text=label, callback_data=d, **kw))
        out.append(line)
    return InlineKeyboardMarkup(inline_keyboard=out)


BACK = [("⬅️ Main Menu", "menu")]
ST = {"pending": "⏳ Pending", "completed": "✅ Completed", "processing": "🔄 Processing", "cancelled": "❌ Cancelled"}

# ───────────────────────── Database ─────────────────────────
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, username TEXT, balance REAL DEFAULT 0,
  banned INTEGER DEFAULT 0, referrer INTEGER, ref_earned REAL DEFAULT 0, joined TEXT);
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, active INTEGER DEFAULT 1, parent_id INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY AUTOINCREMENT, category_id INTEGER, name TEXT,
  price REAL DEFAULT 0, description TEXT DEFAULT '', image TEXT, active INTEGER DEFAULT 1, delivery TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS stock(id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER, data TEXT,
  sold INTEGER DEFAULT 0, order_id INTEGER);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, product_id INTEGER,
  product_name TEXT, price REAL, status TEXT, delivery TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS deposits(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, method TEXT,
  amount REAL, trx_id TEXT, status TEXT DEFAULT 'pending', created TEXT);
CREATE TABLE IF NOT EXISTS payment_methods(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, number TEXT,
  active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS transactions(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, type TEXT,
  amount REAL, note TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS admin_logs(id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, action TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, title TEXT, link TEXT DEFAULT '',
  active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS support_buttons(id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT, url TEXT, style TEXT DEFAULT '',
  enabled INTEGER DEFAULT 1, pos INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS menu_buttons(id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, label TEXT, style TEXT DEFAULT '',
  enabled INTEGER DEFAULT 1, pos INTEGER DEFAULT 0, newline INTEGER DEFAULT 1, kind TEXT DEFAULT 'builtin', value TEXT DEFAULT '');
"""

DEFAULTS = {
    "bot_name": BOT_NAME,
    "welcome_text": ("👑 <b>{bot}</b> 👑\n━━━━━━━━━━━━━━━━━━\n"
                     "✨ স্বাগতম, <b>{name}</b>!\n\n"
                     "🔐 NordVPN • ProtonVPN • ExpressVPN • Surfshark\n"
                     "🌐 SOCKS5 • HTTP/S • Residential • Datacenter Proxy\n\n"
                     "⚡ ইনস্ট্যান্ট ডেলিভারি  |  💎 প্রিমিয়াম কোয়ালিটি  |  🛡 ট্রাস্টেড সার্ভিস"),
    "logo": "",
    "support_contact": SUPPORT_CONTACT,
    "ref_percent": "5",
    "min_deposit": "50",
    "maintenance": "0",
    "support_text": "💬 <b>Contact us for any help:</b>",
    "delivery_mode": "manual",   # manual = Admin হাতে ডেলিভারি দেয় | auto = স্টক থেকে অটো
}


async def fetch(sql, *a):
    async with DB.execute(sql, a) as c:
        return await c.fetchall()


async def one(sql, *a):
    async with DB.execute(sql, a) as c:
        return await c.fetchone()


async def run(sql, *a):
    async with LOCK:
        return await DB.execute(sql, a)


async def tx_block(stmts):
    """একাধিক স্টেটমেন্ট atomic ভাবে চালায়।"""
    async with LOCK:
        await DB.execute("BEGIN IMMEDIATE")
        try:
            for s, p in stmts:
                await DB.execute(s, p)
            await DB.execute("COMMIT")
        except Exception:
            await DB.execute("ROLLBACK")
            raise


async def S(key):
    r = await one("SELECT value FROM settings WHERE key=?", key)
    return r["value"] if r else DEFAULTS.get(key, "")


async def set_S(key, val):
    await run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, val)


# (key, label, color, নিজের সারিতে শুরু?)
DEFAULT_BUTTONS = [
    ("shop", "🛒 VPN Shop", "primary", 1), ("all", "📦 All Products", "primary", 0),
    ("dep", "💰 Deposit", "success", 1), ("wallet", "👛 My Wallet", "success", 0),
    ("orders", "🧾 My Orders", "success", 1), ("txs", "📜 Transactions", "success", 0),
    ("profile", "👤 Profile", "primary", 1), ("ref", "🎁 Referral", "primary", 0),
    ("support", "📞 Support", "danger", 1), ("adm", "👑 Admin Panel", "danger", 1),
]


async def seed_buttons():
    for i, (key, label, style, nl) in enumerate(DEFAULT_BUTTONS):
        await run("INSERT INTO menu_buttons(key,label,style,enabled,pos,newline,kind,value) VALUES(?,?,?,1,?,?,'builtin','')",
                  key, label, style, i, nl)


async def init_db():
    await DB.executescript(SCHEMA)
    cols = [r["name"] for r in await fetch("PRAGMA table_info(products)")]
    if "delivery" not in cols:   # পুরনো ডাটাবেস আপগ্রেড
        await DB.execute("ALTER TABLE products ADD COLUMN delivery TEXT DEFAULT ''")
    ccols = [r["name"] for r in await fetch("PRAGMA table_info(categories)")]
    if "parent_id" not in ccols:   # ফোল্ডারের ভেতর ফোল্ডার (Nested) সাপোর্ট
        await DB.execute("ALTER TABLE categories ADD COLUMN parent_id INTEGER DEFAULT 0")
    if not await one("SELECT 1 FROM payment_methods"):
        for n in ("bKash", "Nagad", "Rocket"):
            await DB.execute("INSERT INTO payment_methods(name,number) VALUES(?,?)", (n, "01XXXXXXXXX (Personal)"))
        await DB.execute("INSERT INTO payment_methods(name,number) VALUES(?,?)",
                         ("Manual Deposit", "Support এ যোগাযোগ করে ডিপোজিট করুন, তারপর Transaction ID দিন।"))
    if not await one("SELECT 1 FROM categories"):
        await DB.execute("INSERT INTO categories(name) VALUES('🛡 Premium VPN')")
        await DB.execute("INSERT INTO categories(name) VALUES('🌐 Proxy Services')")
        seed = [(1, "NordVPN Premium"), (1, "Proton VPN Premium"), (1, "ExpressVPN Premium"),
                (1, "Surfshark VPN Premium"), (1, "CyberGhost VPN"), (1, "Private Internet Access VPN"),
                (2, "Premium SOCKS5 Proxy"), (2, "HTTP / HTTPS Proxy"), (2, "Residential Proxy"),
                (2, "Datacenter Proxy")]
        # active=0: Admin দাম ও স্টক দিয়ে Show করলেই ইউজাররা দেখবে
        for cid, n in seed:
            await DB.execute("INSERT INTO products(category_id,name,price,description,active) VALUES(?,?,0,'',0)", (cid, n))
    if not await one("SELECT 1 FROM menu_buttons"):
        await seed_buttons()
    if not await one("SELECT 1 FROM support_buttons"):   # পুরনো Support কন্টাক্ট থেকে প্রথম বাটন তৈরি
        url = norm_url(await S("support_contact"))
        if url:
            await run("INSERT INTO support_buttons(label,url,style,enabled,pos) VALUES(?,?,?,1,0)", "🙋 Owner Support", url, "success")


async def alog(admin_id, action):
    await run("INSERT INTO admin_logs(admin_id,action,created) VALUES(?,?,?)", admin_id, action, now())


async def ensure_user(tu, ref=None):
    r = await one("SELECT * FROM users WHERE id=?", tu.id)
    if not r:
        if not ref or ref == tu.id or not await one("SELECT 1 FROM users WHERE id=?", ref):
            ref = None
        await run("INSERT INTO users(id,name,username,referrer,joined) VALUES(?,?,?,?,?)",
                  tu.id, tu.full_name, tu.username or "", ref, now())
        if ref:
            await notify(ref, f"🎉 নতুন রেফারেল যুক্ত হয়েছে: <b>{esc(tu.full_name)}</b>")
        r = await one("SELECT * FROM users WHERE id=?", tu.id)
    elif r["name"] != tu.full_name or (r["username"] or "") != (tu.username or ""):
        await run("UPDATE users SET name=?, username=? WHERE id=?", tu.full_name, tu.username or "", tu.id)
    return r


async def notify(uid, text, markup=None):
    for pm in (ParseMode.HTML, None):
        try:
            return await bot.send_message(uid, fancy_html(text) if pm else text, reply_markup=markup, parse_mode=pm)
        except TelegramForbiddenError:
            return None
        except TelegramBadRequest:
            continue
        except Exception as e:  # noqa
            log.warning("notify failed %s: %s", uid, e)
            return None


async def notify_admins(text, markup=None):
    for a in ADMINS:
        bg(notify(a, text, markup))


async def _try_edit(msg, text, markup, photo):
    """আগের মেসেজটাই এডিট করে দেখায় (১টি API কল) – সফল হলে True।"""
    if bool(getattr(msg, "photo", None)) != bool(photo):
        return False                      # টেক্সট ↔ ছবি মিশ্রণ এডিট করা যায় না
    for pm in (ParseMode.HTML, None):
        txt = fancy_html(text) if pm else text
        if photo and len(txt) > 1024:
            return False
        try:
            if photo:
                await msg.edit_media(InputMediaPhoto(media=photo, caption=txt, parse_mode=pm), reply_markup=markup)
            else:
                await msg.edit_text(txt, reply_markup=markup, parse_mode=pm)
            return True
        except TelegramBadRequest as e:
            m = str(e).lower()
            if "not modified" in m:
                return True
            if "parse" in m or "entities" in m:
                continue
            return False
        except Exception:
            return False
    return False


async def _send_new(msg, text, markup, photo):
    for pm in (ParseMode.HTML, None):
        txt = fancy_html(text) if pm else text
        for ph in ([photo, None] if photo and len(txt) <= 1024 else [None]):
            try:
                if ph:
                    return await msg.answer_photo(ph, caption=txt, reply_markup=markup, parse_mode=pm)
                return await msg.answer(txt, reply_markup=markup, parse_mode=pm)
            except TelegramBadRequest as e:
                log.warning("screen send failed: %s", e)


async def screen(t, text, markup=None, photo=None):
    """বাটনে চাপলে আগের মেসেজটাই এডিট হয় (দ্রুত, ফ্লিকার নেই)। এডিট সম্ভব না হলে নতুন পাঠিয়ে পুরনোটা ব্যাকগ্রাউন্ডে মোছে।"""
    is_cb = isinstance(t, CallbackQuery)
    msg = t.message if is_cb else t
    if is_cb:
        bg(t.answer())
        if (markup is None or isinstance(markup, InlineKeyboardMarkup)) and await _try_edit(msg, text, markup, photo):
            return msg
    sent = await _send_new(msg, text, markup, photo)
    if is_cb:
        bg(msg.delete())
    return sent


# ───────────────────────── Business logic ─────────────────────────
PSQL = ("SELECT p.*, (SELECT COUNT(*) FROM stock s WHERE s.product_id=p.id AND s.sold=0) AS stock, "
        "COALESCE(NULLIF(p.delivery,''), (SELECT value FROM settings WHERE key='delivery_mode'), 'manual') AS mode "
        "FROM products p")


async def do_purchase(uid, pid):
    """Manual মোডে অর্ডার 'pending' হয় (ব্যালেন্স কাটা হয়, Admin ডেলিভারি দেয়)। Auto মোডে স্টক থেকে সাথে সাথে ডেলিভারি।"""
    async with LOCK:
        await DB.execute("BEGIN IMMEDIATE")
        try:
            u = await one("SELECT balance FROM users WHERE id=?", uid)
            p = await one(PSQL + " WHERE p.id=? AND p.active=1", pid)
            if not p:
                raise Err("❌ প্রোডাক্টটি পাওয়া যায়নি।")
            if p["price"] <= 0:
                raise Err("❌ এই প্রোডাক্টের দাম সেট করা হয়নি।")
            if u["balance"] < p["price"]:
                raise Err("NOBAL")
            manual = p["mode"] == "manual"
            s = None
            if not manual:
                s = await one("SELECT id,data FROM stock WHERE product_id=? AND sold=0 ORDER BY id LIMIT 1", pid)
                if not s:
                    raise Err("❌ দুঃখিত, স্টক শেষ হয়ে গেছে।")
            await DB.execute("UPDATE users SET balance=balance-? WHERE id=?", (p["price"], uid))
            cur = await DB.execute(
                "INSERT INTO orders(user_id,product_id,product_name,price,status,delivery,created) VALUES(?,?,?,?,?,?,?)",
                (uid, pid, p["name"], p["price"], "pending" if manual else "completed", "" if manual else s["data"], now()))
            oid = cur.lastrowid
            if not manual:
                await DB.execute("UPDATE stock SET sold=1, order_id=? WHERE id=?", (oid, s["id"]))
            await DB.execute("INSERT INTO transactions(user_id,type,amount,note,created) VALUES(?,?,?,?,?)",
                             (uid, "purchase", -p["price"], f"Order #{oid} - {p['name']}", now()))
            await DB.execute("COMMIT")
            return oid, p, (None if manual else s["data"])
        except Exception:
            await DB.execute("ROLLBACK")
            raise


async def approve_deposit(did):
    async with LOCK:
        await DB.execute("BEGIN IMMEDIATE")
        try:
            d = await one("SELECT * FROM deposits WHERE id=?", did)
            if not d or d["status"] != "pending":
                await DB.execute("ROLLBACK")
                return None
            await DB.execute("UPDATE deposits SET status='approved' WHERE id=?", (did,))
            await DB.execute("UPDATE users SET balance=balance+? WHERE id=?", (d["amount"], d["user_id"]))
            await DB.execute("INSERT INTO transactions(user_id,type,amount,note,created) VALUES(?,?,?,?,?)",
                             (d["user_id"], "deposit", d["amount"], f"Deposit #{did} via {d['method']}", now()))
            u = await one("SELECT referrer FROM users WHERE id=?", d["user_id"])
            pct = num(await S("ref_percent")) or 0
            if u and u["referrer"] and pct > 0:
                bonus = round(d["amount"] * pct / 100, 2)
                await DB.execute("UPDATE users SET balance=balance+?, ref_earned=ref_earned+? WHERE id=?",
                                 (bonus, bonus, u["referrer"]))
                await DB.execute("INSERT INTO transactions(user_id,type,amount,note,created) VALUES(?,?,?,?,?)",
                                 (u["referrer"], "referral", bonus, f"Referral bonus (Deposit #{did})", now()))
                d = dict(d, bonus=bonus, referrer=u["referrer"])
            await DB.execute("COMMIT")
            return d
        except Exception:
            await DB.execute("ROLLBACK")
            raise


async def adjust_balance(uid, amount, kind, note):
    await tx_block([
        ("UPDATE users SET balance=balance+? WHERE id=?", (amount, uid)),
        ("INSERT INTO transactions(user_id,type,amount,note,created) VALUES(?,?,?,?,?)", (uid, kind, amount, note, now())),
    ])


# ───────────────────────── Middleware ─────────────────────────
# ── Force Join: চ্যানেলে জয়েন না করলে বট চলবে না ──
FJ_CACHE = {}      # (user_id, chat_id) -> কতক্ষণ পর্যন্ত "জয়েন করা" ধরা হবে
FJ_WARNED = set()


def _status(cm):
    return str(getattr(cm.status, "value", cm.status))


def is_member(cm):
    st = _status(cm)
    if st in ("creator", "administrator", "member"):
        return True
    if st == "restricted":
        return bool(getattr(cm, "is_member", True))
    return False


async def _check_one(uid, ch, fresh, t):
    key = (uid, ch["chat_id"])
    if not fresh and FJ_CACHE.get(key, 0) > t:
        return None
    try:
        cm = await asyncio.wait_for(bot.get_chat_member(ch["chat_id"], uid), 8)
        if is_member(cm):
            FJ_CACHE[key] = t + 180
            return None
        return ch
    except (asyncio.TimeoutError, TelegramRetryAfter, TelegramNetworkError):
        FJ_CACHE[key] = t + 20          # নেটওয়ার্ক ধীর হলে ইউজারকে আটকানো হয় না
        return None
    except Exception as e:  # বট Admin না হলে/চ্যানেল না পেলে ইউজারকে আটকানো হয় না, Admin কে জানানো হয়
        log.warning("force-join check failed for %s: %s", ch["chat_id"], e)
        if ch["chat_id"] not in FJ_WARNED:
            FJ_WARNED.add(ch["chat_id"])
            await notify_admins(f"⚠️ <b>Force Join সমস্যা</b>\n{esc(ch['title'])} চ্যানেলে মেম্বারশিপ চেক করা যাচ্ছে না। "
                                "বটকে ওই চ্যানেলে <b>Admin</b> বানান।")
        return None


async def missing_channels(uid, fresh=False):
    chans = await fetch("SELECT * FROM channels WHERE active=1 ORDER BY id")
    if len(FJ_CACHE) > 20000:
        FJ_CACHE.clear()
    t = time.time()
    res = await asyncio.gather(*(_check_one(uid, ch, fresh, t) for ch in chans))
    return [ch for ch in res if ch]


async def ask_join(event, miss):
    rows = [[(f"📢 Join {ch['title']}", ch["link"], "primary")] for ch in miss if ch["link"]]
    rows.append([("✅ I've Joined", "fj_check", "success")])
    text = ("🔒 <b>Join Required</b>\n━━━━━━━━━━━━━━\nবটটি ব্যবহার করতে নিচের চ্যানেলগুলোতে জয়েন করুন, "
            "তারপর <b>✅ I've Joined</b> বাটনে চাপুন।")
    await screen(event, text, kb(*rows))


class Guard(BaseMiddleware):
    async def __call__(self, handler, event, data):
        u = event.from_user
        if isinstance(event, Message) and event.chat.type != "private":
            return
        if u and not is_admin(u.id):
            r = await one("SELECT banned FROM users WHERE id=?", u.id)
            msg = None
            if r and r["banned"]:
                msg = "🚫 আপনাকে ব্যান করা হয়েছে। সাপোর্টে যোগাযোগ করুন।"
            elif await S("maintenance") == "1":
                msg = "🛠 বট এখন মেইনটেন্যান্স মোডে আছে। কিছুক্ষণ পর আবার চেষ্টা করুন।"
            if msg:
                if isinstance(event, CallbackQuery):
                    return await event.answer(msg, show_alert=True)
                return await event.answer(msg)
            if not (isinstance(event, CallbackQuery) and event.data == "fj_check"):
                miss = await missing_channels(u.id)
                if miss:
                    if isinstance(event, Message) and (event.text or "").startswith("/start"):
                        arg = event.text.split(maxsplit=1)[1] if " " in event.text else ""
                        await ensure_user(u, int(arg[4:]) if arg.startswith("ref_") and arg[4:].isdigit() else None)
                    return await ask_join(event, miss)
        return await handler(event, data)


class IsAdmin(BaseFilter):
    async def __call__(self, event: TelegramObject) -> bool:
        return bool(event.from_user and is_admin(event.from_user.id))


dp.message.outer_middleware(Guard())
dp.callback_query.outer_middleware(Guard())


# ───────────────────────── States ─────────────────────────
class Dep(StatesGroup):
    amount = State()
    trx = State()


class A(StatesGroup):
    add_name = State()
    add_price = State()
    add_desc = State()
    add_cat = State()
    add_img = State()
    edit = State()
    stock = State()
    user_search = State()
    user_amt = State()
    setting = State()
    bc = State()
    bc_ok = State()
    pm_name = State()
    pm_num = State()
    pm_edit = State()
    cat_add = State()
    cat_ren = State()
    btn_label = State()
    btn_kind = State()
    btn_value = State()
    btn_edit = State()
    sup_label = State()
    sup_url = State()
    sup_color = State()
    sup_text = State()
    sup_edit = State()
    deliver = State()
    fj_add = State()
    fj_link = State()


ur = Router()   # user router
ar = Router()   # admin router
ar.message.filter(IsAdmin())
ar.callback_query.filter(IsAdmin())


# ═════════════════════════ USER PANEL ═════════════════════════
async def main_kb(adm):
    """চ্যাটের নিচের স্থায়ী রঙিন মেনু – ডাটাবেসের Button Settings থেকে তৈরি হয়।"""
    rows = await fetch("SELECT * FROM menu_buttons WHERE enabled=1 ORDER BY pos, id")
    layout = []
    for r in rows:
        if r["key"] == "adm" and not adm:
            continue
        if not layout or r["newline"] or len(layout[-1]) >= 4:
            layout.append([r])
        else:
            layout[-1].append(r)
    if not layout:
        return ReplyKeyboardRemove()
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=fancy(b["label"].upper()), **({"style": b["style"]} if b["style"] else {}))
                   for b in row] for row in layout],
        resize_keyboard=True, input_field_placeholder="𝐒𝐞𝐥𝐞𝐜𝐭 𝐚𝐧 𝐨𝐩𝐭𝐢𝐨𝐧 👇")


async def send_menu(t, keyboard=None):
    """keyboard=None → /start (মেসেজ) এ নিচের কিবোর্ড পাঠায়; বাটন-ব্যাকে (callback) পাঠায় না, তাই দ্রুত এডিট হয়।"""
    if keyboard is None:
        keyboard = not isinstance(t, CallbackQuery)
    u = t.from_user
    row = await ensure_user(u)
    text = (await S("welcome_text")).replace("{name}", esc(u.full_name)).replace("{bot}", esc(await S("bot_name")))
    text += f"\n\n💰 <b>Balance:</b> {money(row['balance'])}"
    await screen(t, text, (await main_kb(is_admin(u.id))) if keyboard else None, (await S("logo")) or None)


@ur.message(CommandStart())
async def start(m: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    ref = None
    if command.args and command.args.startswith("ref_") and command.args[4:].isdigit():
        ref = int(command.args[4:])
    await ensure_user(m.from_user, ref)
    await send_menu(m)


@ur.callback_query(F.data == "menu")
async def menu(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await send_menu(c)


def norm_url(x):
    x = (x or "").strip()
    if x.startswith("@") and len(x) > 1:
        return "https://t.me/" + x[1:]
    if x.startswith(("http://", "https://")):
        return x
    if x.startswith("t.me/") or re.match(r"^[\w.-]+\.[A-Za-z]{2,}/", x):
        return "https://" + x
    return None


class MenuBtn(BaseFilter):
    async def __call__(self, m: Message):
        if not m.text:
            return False
        for r in await fetch("SELECT * FROM menu_buttons WHERE enabled=1"):
            if fancy(r["label"].upper()) == m.text:
                return {"btn": r}
        return False


@dp.message(MenuBtn())
async def reply_menu(m: Message, state: FSMContext, btn):
    await state.clear()
    await ensure_user(m.from_user)
    if btn["kind"] == "link":
        url = norm_url(btn["value"])
        if not url:
            return
        return await screen(m, f"<b>{esc(btn['label'])}</b>", kb([("🔗 Open", url, "primary")], BACK))
    if btn["kind"] == "text":
        return await screen(m, btn["value"] or "—", kb(BACK))
    k = btn["key"]
    if k == "adm":
        if is_admin(m.from_user.id):
            await admin_home(m, state)
        return
    if k == "dep":
        return await dep(m, state)
    fn = {"shop": shop, "all": all_products, "wallet": wallet, "orders": orders, "txs": txs,
          "profile": profile, "ref": ref, "support": support}.get(k)
    if fn:
        await fn(m)


@ur.callback_query(F.data == "fj_check")
async def fj_check(c: CallbackQuery, state: FSMContext):
    if await missing_channels(c.from_user.id, fresh=True):
        return await c.answer("❌ আপনি এখনো সব চ্যানেলে জয়েন করেননি!", show_alert=True)
    await state.clear()
    await send_menu(c, keyboard=True)


# ── Shop ──
def descendants(cid, cats):
    out, changed = {cid}, True
    while changed:
        changed = False
        for r in cats:
            if r["parent_id"] in out and r["id"] not in out:
                out.add(r["id"])
                changed = True
    return out


def cat_path(cid, cats):
    by, parts, seen = {r["id"]: r for r in cats}, [], set()
    while cid and cid in by and cid not in seen:
        seen.add(cid)
        parts.append(by[cid]["name"])
        cid = by[cid]["parent_id"]
    return " › ".join(reversed(parts))


async def folder_count(cid, cats):
    ids = list(descendants(cid, cats))
    q = ",".join("?" * len(ids))
    return (await one(f"SELECT COUNT(*) n FROM products WHERE active=1 AND category_id IN ({q})", *ids))["n"]


@ur.callback_query(F.data == "shop")
async def shop(c: CallbackQuery):
    cats = await fetch("SELECT * FROM categories ORDER BY id")
    rows = [[(f"{r['name']} ({await folder_count(r['id'], cats)})", f"cat:{r['id']}", "primary")]
            for r in cats if r["active"] and not r["parent_id"]]
    if await one("SELECT 1 FROM menu_buttons WHERE key='all' AND enabled=1"):
        rows.append([("📦 All Products", "all")])
    rows.append(BACK)
    await screen(c, "🛒 <b>Premium VPN Shop</b>\n━━━━━━━━━━━━━━\nআপনার পছন্দের ফোল্ডার বেছে নিন 👇", kb(*rows))


async def folder_view(c, cid):
    cats = await fetch("SELECT * FROM categories ORDER BY id")
    me = next((r for r in cats if r["id"] == cid), None)
    if not me or not me["active"]:
        return await screen(c, "😔 ফোল্ডার পাওয়া যায়নি।", kb([("⬅️ Shop", "shop")]))
    btns = [[(f"{r['name']} ({await folder_count(r['id'], cats)})", f"cat:{r['id']}", "primary")]
            for r in cats if r["parent_id"] == cid and r["active"]]
    for r in await fetch(PSQL + " WHERE p.active=1 AND p.category_id=? ORDER BY p.id", cid):
        ok = r["mode"] == "manual" or r["stock"]
        btns.append([(f"{'💎' if ok else '❌'} {r['name']} • {money(r['price'])}", f"prod:{r['id']}", "primary" if ok else "danger")])
    back = ("⬅️ Back", f"cat:{me['parent_id']}" if me["parent_id"] else "shop")
    head = f"📂 <b>{esc(me['name'])}</b>\n━━━━━━━━━━━━━━\n"
    text = head + ("নির্বাচন করুন 👇" if btns else "😔 এই ফোল্ডারে এখন কিছু নেই।")
    await screen(c, text, kb(*btns, [back]))


async def plist(c, cat=None):
    if cat:
        rows = await fetch(PSQL + " WHERE p.active=1 AND p.category_id=? ORDER BY p.id", cat)
        back = ("⬅️ Back", "shop")
    else:
        rows = await fetch(PSQL + " WHERE p.active=1 ORDER BY p.id")
        back = ("⬅️ Main Menu", "menu")
    if not rows:
        return await screen(c, "😔 এই মুহূর্তে কোনো প্রোডাক্ট নেই।", kb([back]))
    btns = [[(f"{'💎' if (r['mode'] == 'manual' or r['stock']) else '❌'} {r['name']} • {money(r['price'])}", f"prod:{r['id']}", "primary")] for r in rows]
    await screen(c, "📦 <b>Available Products</b>\n━━━━━━━━━━━━━━\n💎 = স্টকে আছে   ❌ = স্টক শেষ", kb(*btns, [back]))


@ur.callback_query(F.data == "all")
async def all_products(c: CallbackQuery):
    await plist(c)


@ur.callback_query(F.data.startswith("cat:"))
async def cat_products(c: CallbackQuery):
    await folder_view(c, int(c.data.split(":")[1]))


@ur.callback_query(F.data.startswith("prod:"))
async def prod(c: CallbackQuery):
    p = await one(PSQL + " WHERE p.id=? AND p.active=1", int(c.data.split(":")[1]))
    if not p:
        return await c.answer("প্রোডাক্ট পাওয়া যায়নি", show_alert=True)
    manual = p["mode"] == "manual"
    stock = "✅ Available • ⏱ Admin ডেলিভারি দেবে" if manual else (f"✅ {p['stock']} টি আছে" if p["stock"] else "❌ স্টক শেষ")
    text = (f"💎 <b>{esc(p['name'])}</b>\n━━━━━━━━━━━━━━\n"
            f"📝 {esc(p['description']) or 'Premium quality service'}\n\n"
            f"💵 <b>Price:</b> {money(p['price'])}\n📦 <b>Stock:</b> {stock}")
    rows = []
    if manual or p["stock"]:
        rows.append([("🛒 Buy Now", f"buy:{p['id']}")])
    rows.append([("⬅️ Back", f"cat:{p['category_id']}")])
    await screen(c, text, kb(*rows), p["image"])


@ur.callback_query(F.data.startswith("buy:"))
async def buy(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    p = await one(PSQL + " WHERE p.id=? AND p.active=1", pid)
    if not p or not (p["mode"] == "manual" or p["stock"]):
        return await c.answer("❌ স্টক শেষ", show_alert=True)
    u = await ensure_user(c.from_user)
    text = (f"🧾 <b>Order Confirmation</b>\n━━━━━━━━━━━━━━\n💎 {esc(p['name'])}\n💵 Price: {money(p['price'])}\n"
            f"👛 Your Balance: {money(u['balance'])}")
    if u["balance"] < p["price"]:
        text += f"\n\n⚠️ ব্যালেন্স কম! আরও {money(p['price'] - u['balance'])} দরকার।"
        rows = [[("💰 Deposit", "dep")], [("⬅️ Back", f"prod:{pid}")]]
    else:
        rows = [[("✅ Confirm Purchase", f"buyok:{pid}"), ("❌ Cancel", f"prod:{pid}")]]
    await screen(c, text, kb(*rows))


@ur.callback_query(F.data.startswith("buyok:"))
async def buyok(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    try:
        oid, p, data = await do_purchase(c.from_user.id, pid)
    except Err as e:
        if str(e) == "NOBAL":
            return await c.answer("❌ ব্যালেন্স যথেষ্ট নয়। আগে ডিপোজিট করুন।", show_alert=True)
        return await c.answer(str(e), show_alert=True)
    if data is None:   # Manual ডেলিভারি – Admin এর কাছে রিকোয়েস্ট যায়
        text = (f"✅ <b>অর্ডার জমা হয়েছে!</b>\n━━━━━━━━━━━━━━\n🧾 Order #{oid}\n💎 {esc(p['name'])}\n💵 {money(p['price'])}\n\n"
                "⏳ <b>Admin আপনার অর্ডার প্রসেস করছে।</b>\nপ্রোডাক্ট তৈরি হলে এই বটেই আপনাকে পাঠিয়ে দেওয়া হবে।")
        await screen(c, text, kb([("🧾 My Orders", "orders")], BACK))
        uname = f" @{esc(c.from_user.username)}" if c.from_user.username else ""
        await notify_admins(
            f"🛒 <b>New Order #{oid} — ডেলিভারি দরকার</b>\n👤 {esc(c.from_user.full_name)} (<code>{c.from_user.id}</code>){uname}\n"
            f"💎 {esc(p['name'])}\n💵 {money(p['price'])}",
            kb([("📤 Deliver", f"dlv:{oid}", "success"), ("❌ Reject & Refund", f"aor:{oid}", "danger")]))
        return
    text = (f"🎉 <b>Purchase Successful!</b>\n━━━━━━━━━━━━━━\n🧾 Order #{oid}\n💎 {esc(p['name'])}\n"
            f"💵 {money(p['price'])}\n\n🔐 <b>আপনার প্রোডাক্ট:</b>\n<code>{esc(data)}</code>\n\n"
            "⚠️ এটি নিরাপদ জায়গায় সংরক্ষণ করুন।")
    await screen(c, text, kb([("🧾 My Orders", "orders")], BACK))
    await notify_admins(f"🛒 <b>New Order #{oid}</b>\n👤 {esc(c.from_user.full_name)} (<code>{c.from_user.id}</code>)\n"
                        f"💎 {esc(p['name'])} — {money(p['price'])}")


# ── Wallet / Orders / Transactions ──
@ur.callback_query(F.data == "wallet")
async def wallet(c: CallbackQuery):
    u = await ensure_user(c.from_user)
    dep = (await one("SELECT COALESCE(SUM(amount),0) s FROM deposits WHERE user_id=? AND status='approved'", c.from_user.id))["s"]
    spent = (await one("SELECT COALESCE(SUM(price),0) s FROM orders WHERE user_id=? AND status!='cancelled'", c.from_user.id))["s"]
    text = (f"👛 <b>My Wallet</b>\n━━━━━━━━━━━━━━\n💰 Balance: <b>{money(u['balance'])}</b>\n"
            f"📥 Total Deposit: {money(dep)}\n🛍 Total Spent: {money(spent)}")
    await screen(c, text, kb([("💰 Deposit", "dep"), ("📜 Transactions", "txs")], BACK))


@ur.callback_query(F.data == "orders")
async def orders(c: CallbackQuery):
    rows = await fetch("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10", c.from_user.id)
    if not rows:
        return await screen(c, "🧾 আপনার কোনো অর্ডার নেই।", kb([("🛒 Shop", "shop")], BACK))
    btns = [[(f"#{r['id']} {r['product_name']} • {ST.get(r['status'], r['status'])}", f"order:{r['id']}")] for r in rows]
    await screen(c, "🧾 <b>My Orders</b> (সর্বশেষ ১০টি)", kb(*btns, BACK))


@ur.callback_query(F.data.startswith("order:"))
async def order_view(c: CallbackQuery):
    r = await one("SELECT * FROM orders WHERE id=? AND user_id=?", int(c.data.split(":")[1]), c.from_user.id)
    if not r:
        return await c.answer("পাওয়া যায়নি", show_alert=True)
    text = (f"🧾 <b>Order #{r['id']}</b>\n━━━━━━━━━━━━━━\n💎 {esc(r['product_name'])}\n💵 {money(r['price'])}\n"
            f"📅 {r['created']}\n📌 Status: {ST.get(r['status'], r['status'])}")
    if r["status"] != "cancelled" and r["delivery"]:
        text += f"\n\n🔐 <b>Delivery:</b>\n<code>{esc(r['delivery'])}</code>"
    elif r["status"] in ("pending", "processing"):
        text += "\n\n⏳ Admin আপনার অর্ডার প্রসেস করছে। ডেলিভারি হলে এখানে ও মেসেজে পাবেন।"
    await screen(c, text, kb([("⬅️ Orders", "orders")], BACK))


@ur.callback_query(F.data == "txs")
async def txs(c: CallbackQuery):
    rows = await fetch("SELECT * FROM transactions WHERE user_id=? ORDER BY id DESC LIMIT 15", c.from_user.id)
    if not rows:
        text = "📜 কোনো ট্রানজ্যাকশন নেই।"
    else:
        text = "📜 <b>Transaction History</b>\n━━━━━━━━━━━━━━\n" + "\n".join(
            f"{'🟢' if r['amount'] >= 0 else '🔴'} {'+' if r['amount'] >= 0 else '-'}{money(abs(r['amount']))} • {esc(r['note'])}\n   🕒 {r['created']}"
            for r in rows)
    await screen(c, text, kb(BACK))


# ── Deposit ──
@ur.callback_query(F.data == "dep")
async def dep(c: CallbackQuery, state: FSMContext):
    await state.clear()
    pms = await fetch("SELECT * FROM payment_methods WHERE active=1 ORDER BY id")
    if not pms:
        return await screen(c, "😔 এখন কোনো পেমেন্ট মেথড চালু নেই।", kb(BACK))
    btns = [[(f"💳 {p['name']}", f"depm:{p['id']}")] for p in pms]
    await screen(c, "💰 <b>Deposit Balance</b>\n━━━━━━━━━━━━━━\nপেমেন্ট মেথড বেছে নিন 👇", kb(*btns, BACK))


@ur.callback_query(F.data.startswith("depm:"))
async def depm(c: CallbackQuery, state: FSMContext):
    pm = await one("SELECT * FROM payment_methods WHERE id=? AND active=1", int(c.data.split(":")[1]))
    if not pm:
        return await c.answer("মেথড পাওয়া যায়নি", show_alert=True)
    await state.set_state(Dep.amount)
    await state.update_data(method=pm["name"])
    mn = await S("min_deposit")
    text = (f"💳 <b>{esc(pm['name'])}</b>\n━━━━━━━━━━━━━━\n📲 <code>{esc(pm['number'])}</code>\n\n"
            f"১️⃣ উপরের নাম্বারে টাকা পাঠান\n২️⃣ এখন কত টাকা পাঠিয়েছেন তা লিখুন (সর্বনিম্ন ৳{esc(mn)}):")
    await screen(c, text, kb([("❌ Cancel", "menu")]))


@ur.message(Dep.amount, F.text)
async def dep_amount(m: Message, state: FSMContext):
    v = num(m.text)
    mn = num(await S("min_deposit")) or 0
    if v is None or v < mn:
        return await m.answer(f"❌ সঠিক পরিমাণ লিখুন (সর্বনিম্ন {money(mn)})")
    await state.update_data(amount=v)
    await state.set_state(Dep.trx)
    await m.answer("🔖 এবার আপনার <b>Transaction ID</b> লিখুন:", parse_mode=ParseMode.HTML,
                   reply_markup=kb([("❌ Cancel", "menu")]))


@ur.message(Dep.trx, F.text)
async def dep_trx(m: Message, state: FSMContext):
    trx = m.text.strip()
    d = await state.get_data()
    if len(trx) < 4 or len(trx) > 40 or " " in trx:
        return await m.answer("❌ সঠিক Transaction ID দিন (স্পেস ছাড়া)।")
    if await one("SELECT 1 FROM deposits WHERE lower(trx_id)=lower(?) AND status!='rejected'", trx):
        return await m.answer("⚠️ এই Transaction ID আগেই ব্যবহার হয়েছে।")
    await state.clear()
    cur = await run("INSERT INTO deposits(user_id,method,amount,trx_id,created) VALUES(?,?,?,?,?)",
                    m.from_user.id, d["method"], d["amount"], trx, now())
    did = cur.lastrowid
    await m.answer(f"✅ <b>ডিপোজিট রিকোয়েস্ট জমা হয়েছে!</b>\n🆔 #{did}\n💵 {money(d['amount'])} via {esc(d['method'])}\n"
                   "⏳ Admin অ্যাপ্রুভ করলে ব্যালেন্স অটো যুক্ত হবে।",
                   parse_mode=ParseMode.HTML, reply_markup=kb(BACK))
    await notify_admins(
        f"💳 <b>New Deposit #{did}</b>\n👤 {esc(m.from_user.full_name)} (<code>{m.from_user.id}</code>)\n"
        f"💵 {money(d['amount'])} via {esc(d['method'])}\n🔖 TrxID: <code>{esc(trx)}</code>",
        kb([("✅ Approve", f"dpa:{did}"), ("❌ Reject", f"dpr:{did}")]))


# ── Profile / Referral / Support ──
@ur.callback_query(F.data == "profile")
async def profile(c: CallbackQuery):
    u = await ensure_user(c.from_user)
    oc = (await one("SELECT COUNT(*) n FROM orders WHERE user_id=?", u["id"]))["n"]
    rc = (await one("SELECT COUNT(*) n FROM users WHERE referrer=?", u["id"]))["n"]
    text = (f"👤 <b>User Profile</b>\n━━━━━━━━━━━━━━\n🆔 ID: <code>{u['id']}</code>\n📛 Name: {esc(u['name'])}\n"
            f"🔗 Username: {'@' + esc(u['username']) if u['username'] else '—'}\n💰 Balance: {money(u['balance'])}\n"
            f"🛍 Orders: {oc}\n👥 Referrals: {rc}\n📅 Joined: {u['joined']}")
    await screen(c, text, kb(BACK))


@ur.callback_query(F.data == "ref")
async def ref(c: CallbackQuery):
    u = await ensure_user(c.from_user)
    me = await bot.me()
    cnt = (await one("SELECT COUNT(*) n FROM users WHERE referrer=?", u["id"]))["n"]
    pct = await S("ref_percent")
    text = (f"🎁 <b>Referral Program</b>\n━━━━━━━━━━━━━━\nবন্ধুদের ইনভাইট করুন — তাদের প্রতিটি ডিপোজিটে "
            f"<b>{esc(pct)}%</b> বোনাস পাবেন!\n\n🔗 আপনার লিংক:\n<code>https://t.me/{me.username}?start=ref_{u['id']}</code>\n\n"
            f"👥 Total Referrals: {cnt}\n💵 Total Earned: {money(u['ref_earned'])}")
    await screen(c, text, kb(BACK))


@ur.callback_query(F.data == "support")
async def support(c: CallbackQuery):
    rows = await fetch("SELECT * FROM support_buttons WHERE enabled=1 ORDER BY pos, id")
    btns = [[(r["label"], r["url"], r["style"] or "")] for r in rows]
    btns.append([("❌ Close", "close", "danger")])
    await screen(c, await S("support_text"), kb(*btns))


@ur.callback_query(F.data == "close")
async def close_msg(c: CallbackQuery):
    with suppress(Exception):
        await c.answer()
    with suppress(Exception):
        await c.message.delete()


# ═════════════════════════ ADMIN PANEL ═════════════════════════
ADM_KB = kb(
    [("📦 Products", "adm_prod", "primary"), ("📁 Folders", "adm_cat", "primary")],
    [("👥 Users", "adm_users", "success"), ("💳 Deposits", "adm_dep", "success")],
    [("🧾 Orders", "adm_ord", "success"), ("📊 Transactions", "adm_tx", "success")],
    [("📢 Broadcast", "adm_bc", "primary"), ("💱 Payment Methods", "adm_pm", "primary")],
    [("⚙️ Settings", "adm_set", "primary"), ("📈 Statistics", "adm_stats", "primary")],
    [("📝 Activity Logs", "adm_logs", "success"), ("🎛 Button Settings", "adm_btn", "primary")],
    [("🔒 Force Join Channels", "adm_fj", "success"), ("📞 Support Buttons", "adm_sup", "primary")],
    BACK)
BK_ADM = [("⬅️ Admin Panel", "adm")]


@ar.message(Command("admin"))
async def admin_cmd(m: Message, state: FSMContext):
    await state.clear()
    await screen(m, "👑 <b>Admin Panel</b>\n━━━━━━━━━━━━━━", ADM_KB)


@ar.callback_query(F.data == "adm")
async def admin_home(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await screen(c, "👑 <b>Admin Panel</b>\n━━━━━━━━━━━━━━", ADM_KB)


# ── Products ──
@ar.callback_query(F.data == "adm_prod")
async def adm_prod(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await fetch(PSQL + " ORDER BY p.id")
    btns = [[(f"{'🟢' if r['active'] else '🔴'} {r['name']} • {money(r['price'])} • 📦{r['stock']}", f"pa:{r['id']}")] for r in rows]
    await screen(c, "📦 <b>Manage Products</b>\n🟢 Visible  🔴 Hidden", kb(*btns, [("➕ Add Product", "pnew")], BK_ADM))


async def pcard(t, pid):
    p = await one(PSQL + " WHERE p.id=?", pid)
    if not p:
        return await screen(t, "❌ প্রোডাক্ট নেই", kb([("⬅️ Back", "adm_prod")]))
    cat = await one("SELECT name FROM categories WHERE id=?", p["category_id"])
    text = (f"📦 <b>{esc(p['name'])}</b> (#{pid})\n━━━━━━━━━━━━━━\n🗂 {esc(cat['name']) if cat else '—'}\n"
            f"💵 {money(p['price'])}\n📦 Stock: {p['stock']}\n🚚 Delivery: {'Manual (Admin)' if p['mode'] == 'manual' else 'Auto (Stock)'}{'' if p['delivery'] else ' • Global'}\n👁 {'Visible 🟢' if p['active'] else 'Hidden 🔴'}\n"
            f"📝 {esc(p['description']) or '—'}")
    await screen(t, text, kb(
        [("✏️ Name", f"pe:name:{pid}"), ("💵 Price", f"pe:price:{pid}")],
        [("📝 Description", f"pe:desc:{pid}"), ("🖼 Image", f"pe:img:{pid}")],
        [("🗂 Category", f"pe:cat:{pid}"), ("📦 Add Stock", f"pst:{pid}")],
        [("🧹 Clear Stock", f"pclr:{pid}"), ("👁 Show/Hide", f"pt:{pid}")],
        [("🚚 Delivery Mode", f"pdm:{pid}"), ("🗑 Delete", f"pdel:{pid}")], [("⬅️ Products", "adm_prod")]), p["image"])


@ar.callback_query(F.data.startswith("pa:"))
async def pa(c: CallbackQuery):
    await pcard(c, int(c.data.split(":")[1]))


@ar.callback_query(F.data.startswith("pt:"))
async def pt(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    await run("UPDATE products SET active=1-active WHERE id=?", pid)
    await alog(c.from_user.id, f"Toggled product #{pid}")
    await pcard(c, pid)


@ar.callback_query(F.data.startswith("pdm:"))
async def pdm(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    r = await one("SELECT delivery FROM products WHERE id=?", pid)
    nxt = {"": "manual", "manual": "auto", "auto": ""}[r["delivery"] or ""]
    await run("UPDATE products SET delivery=? WHERE id=?", nxt, pid)
    await alog(c.from_user.id, f"Delivery mode of #{pid} -> {nxt or 'global'}")
    await pcard(c, pid)


@ar.callback_query(F.data.startswith("pclr:"))
async def pclr(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    await run("DELETE FROM stock WHERE product_id=? AND sold=0", pid)
    await alog(c.from_user.id, f"Cleared unsold stock of #{pid}")
    await c.answer("🧹 অবিক্রীত স্টক মুছে ফেলা হয়েছে", show_alert=True)
    await pcard(c, pid)


@ar.callback_query(F.data.startswith("pdel:"))
async def pdel(c: CallbackQuery):
    pid = c.data.split(":")[1]
    await screen(c, "⚠️ প্রোডাক্টটি ডিলিট করবেন? (অবিক্রীত স্টকও মুছে যাবে)",
                 kb([("🗑 Yes, Delete", f"pdelok:{pid}"), ("❌ No", f"pa:{pid}")]))


@ar.callback_query(F.data.startswith("pdelok:"))
async def pdelok(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    await tx_block([("DELETE FROM stock WHERE product_id=? AND sold=0", (pid,)), ("DELETE FROM products WHERE id=?", (pid,))])
    await alog(c.from_user.id, f"Deleted product #{pid}")
    await screen(c, "✅ ডিলিট হয়েছে।", kb([("⬅️ Products", "adm_prod")]))


@ar.callback_query(F.data.startswith("pst:"))
async def pst(c: CallbackQuery, state: FSMContext):
    pid = int(c.data.split(":")[1])
    await state.set_state(A.stock)
    await state.update_data(pid=pid)
    await screen(c, "📦 <b>Add Stock</b>\n\nপ্রতি লাইনে ১টি আইটেম পাঠান (যেমন: <code>email:password</code> বা <code>ip:port:user:pass</code>)।\n"
                    "মাল্টি-লাইন আইটেম হলে আইটেমগুলোর মাঝে <code>===</code> দিন।",
                 kb([("❌ Cancel", f"pa:{pid}")]))


@ar.message(A.stock, F.text)
async def stock_in(m: Message, state: FSMContext):
    d = await state.get_data()
    raw = m.text.strip()
    items = raw.split("===") if "===" in raw else raw.splitlines()
    items = [i.strip() for i in items if i.strip()]
    if not items:
        return await m.answer("❌ কিছু পাওয়া যায়নি")
    await tx_block([("INSERT INTO stock(product_id,data) VALUES(?,?)", (d["pid"], i)) for i in items])
    await state.clear()
    await alog(m.from_user.id, f"Added {len(items)} stock to #{d['pid']}")
    await m.answer(f"✅ {len(items)} টি আইটেম যুক্ত হয়েছে।")
    await pcard(m, d["pid"])


@ar.callback_query(F.data.startswith("pe:"))
async def pe(c: CallbackQuery, state: FSMContext):
    _, f, pid = c.data.split(":")
    pid = int(pid)
    if f == "cat":
        cats = await fetch("SELECT * FROM categories ORDER BY id")
        items = sorted(((r["id"], cat_path(r["id"], cats)) for r in cats), key=lambda x: x[1].lower())
        return await screen(c, "📁 ফোল্ডার বেছে নিন:", kb(*[[(path, f"pc:{pid}:{i}")] for i, path in items], [("⬅️ Back", f"pa:{pid}")]))
    await state.set_state(A.edit)
    await state.update_data(f=f, pid=pid)
    prompts = {"name": "✏️ নতুন নাম লিখুন:", "price": "💵 নতুন দাম লিখুন:", "desc": "📝 নতুন ডেসক্রিপশন লিখুন:",
               "img": "🖼 নতুন ছবি পাঠান:"}
    await screen(c, prompts[f], kb([("❌ Cancel", f"pa:{pid}")]))


@ar.callback_query(F.data.startswith("pc:"))
async def pc(c: CallbackQuery):
    _, pid, cid = c.data.split(":")
    await run("UPDATE products SET category_id=? WHERE id=?", int(cid), int(pid))
    await alog(c.from_user.id, f"Changed category of #{pid}")
    await pcard(c, int(pid))


@ar.message(A.edit, F.text)
async def edit_text(m: Message, state: FSMContext):
    d = await state.get_data()
    f, pid = d["f"], d["pid"]
    if f == "name":
        col, val = "name", m.text.strip()
    elif f == "price":
        val = num(m.text)
        if val is None or val < 0:
            return await m.answer("❌ সঠিক সংখ্যা দিন")
        col = "price"
    elif f == "desc":
        col, val = "description", m.text.strip()
    else:
        return await m.answer("🖼 ছবি পাঠান")
    await run(f"UPDATE products SET {col}=? WHERE id=?", val, pid)
    await state.clear()
    await alog(m.from_user.id, f"Edited product #{pid} {col}")
    await pcard(m, pid)


@ar.message(A.edit, F.photo)
async def edit_photo(m: Message, state: FSMContext):
    d = await state.get_data()
    if d["f"] != "img":
        return await m.answer("❌ টেক্সট পাঠান")
    await run("UPDATE products SET image=? WHERE id=?", m.photo[-1].file_id, d["pid"])
    await state.clear()
    await alog(m.from_user.id, f"Changed image of #{d['pid']}")
    await pcard(m, d["pid"])


# Add product flow
@ar.callback_query(F.data == "pnew")
async def pnew(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.add_name)
    await screen(c, "➕ <b>New Product</b>\n\nপ্রোডাক্টের নাম লিখুন:", kb([("❌ Cancel", "adm_prod")]))


@ar.message(A.add_name, F.text)
async def pn1(m: Message, state: FSMContext):
    await state.update_data(name=m.text.strip())
    await state.set_state(A.add_price)
    await m.answer("💵 দাম লিখুন (সংখ্যায়):")


@ar.message(A.add_price, F.text)
async def pn2(m: Message, state: FSMContext):
    v = num(m.text)
    if v is None or v < 0:
        return await m.answer("❌ সঠিক সংখ্যা দিন")
    await state.update_data(price=v)
    await state.set_state(A.add_desc)
    await m.answer("📝 ডেসক্রিপশন লিখুন:")


@ar.message(A.add_desc, F.text)
async def pn3(m: Message, state: FSMContext):
    await state.update_data(desc=m.text.strip())
    await state.set_state(A.add_cat)
    cats = await fetch("SELECT * FROM categories ORDER BY id")
    items = sorted(((r["id"], cat_path(r["id"], cats)) for r in cats), key=lambda x: x[1].lower())
    await m.answer("📁 প্রোডাক্টটি কোন ফোল্ডারে থাকবে?", reply_markup=kb(*[[(path, f"pcat:{i}")] for i, path in items]))


@ar.callback_query(A.add_cat, F.data.startswith("pcat:"))
async def pn4(c: CallbackQuery, state: FSMContext):
    await state.update_data(cat=int(c.data.split(":")[1]))
    await state.set_state(A.add_img)
    await screen(c, "🖼 প্রোডাক্টের ছবি পাঠান (অথবা Skip করুন):", kb([("⏭ Skip", "pskip")]))


async def finish_product(t, state, image):
    d = await state.get_data()
    await state.clear()
    cur = await run("INSERT INTO products(category_id,name,price,description,image,active) VALUES(?,?,?,?,?,1)",
                    d["cat"], d["name"], d["price"], d["desc"], image)
    await alog(t.from_user.id, f"Added product #{cur.lastrowid} {d['name']}")
    await pcard(t, cur.lastrowid)


@ar.message(A.add_img, F.photo)
async def pn5(m: Message, state: FSMContext):
    await finish_product(m, state, m.photo[-1].file_id)


@ar.callback_query(A.add_img, F.data == "pskip")
async def pn5s(c: CallbackQuery, state: FSMContext):
    await finish_product(c, state, None)


# ── Folders (Nested Categories) ──
async def folder_items():
    cats = await fetch("SELECT * FROM categories ORDER BY id")
    return cats, sorted(((r, cat_path(r["id"], cats)) for r in cats), key=lambda x: x[1].lower())


@ar.callback_query(F.data == "adm_cat")
async def adm_cat(c: CallbackQuery, state: FSMContext):
    await state.clear()
    cats, items = await folder_items()
    btns = [[(("" if r["active"] else "🙈 ") + path, f"ct:{r['id']}", "primary" if not r["parent_id"] else "success")] for r, path in items]
    await screen(c, "📁 <b>Folders</b>\n━━━━━━━━━━━━━━\nশপের ফোল্ডার এখান থেকে বানান। ফোল্ডারের ভেতরে আরও ফোল্ডার (Subfolder) রাখা যায়।\n"
                    "যেমন: <b>NORD VPN</b> ফোল্ডারে → 7 DAYS, 30 DAYS প্রোডাক্ট।\n\n🔵 = মূল ফোল্ডার   🟢 = সাবফোল্ডার   🙈 = লুকানো",
                 kb(*btns, [("➕ Add Folder", "cnew")], BK_ADM))


async def ctcard(t, cid):
    cats = await fetch("SELECT * FROM categories ORDER BY id")
    r = next((x for x in cats if x["id"] == cid), None)
    if not r:
        return await screen(t, "❌ ফোল্ডার পাওয়া যায়নি", kb([("⬅️ Folders", "adm_cat")]))
    n = (await one("SELECT COUNT(*) n FROM products WHERE category_id=?", cid))["n"]
    subs = sum(1 for x in cats if x["parent_id"] == cid)
    text = (f"📁 <b>{esc(r['name'])}</b>\n━━━━━━━━━━━━━━\n📍 {esc(cat_path(cid, cats))}\n📦 প্রোডাক্ট: {n}\n📂 সাবফোল্ডার: {subs}\n"
            f"Status: {'🟢 Visible' if r['active'] else '🔴 Hidden'}")
    await screen(t, text, kb([("👁 Show/Hide", f"ctt:{cid}"), ("✏️ Rename", f"ctr:{cid}")],
                             [("➕ Add Subfolder", f"cnp:{cid}"), ("📥 Add Products", f"ctap:{cid}")],
                             [("↪️ Move Folder", f"ctm:{cid}"), ("🗑 Delete", f"ctd:{cid}")],
                             [("⬅️ Folders", "adm_cat")]))


@ar.callback_query(F.data.startswith("ct:"))
async def ct(c: CallbackQuery):
    await ctcard(c, int(c.data.split(":")[1]))


@ar.callback_query(F.data == "cnew")
async def cnew(c: CallbackQuery, state: FSMContext):
    await state.clear()
    cats, items = await folder_items()
    btns = [[("📂 Main (Top Level)", "cnp:0", "success")]] + [[(path, f"cnp:{r['id']}")] for r, path in items]
    await screen(c, "➕ <b>New Folder</b>\n\nফোল্ডারটি কোথায় থাকবে?", kb(*btns, [("❌ Cancel", "adm_cat")]))


@ar.callback_query(F.data.startswith("cnp:"))
async def cnp(c: CallbackQuery, state: FSMContext):
    parent = int(c.data.split(":")[1])
    await state.set_state(A.cat_add)
    await state.update_data(parent=parent)
    await screen(c, "ফোল্ডারের নাম লিখুন (ইমোজি সহ, যেমন: 🔐 NORD VPN):", kb([("❌ Cancel", "adm_cat")]))


@ar.message(A.cat_add, F.text)
async def cat_add(m: Message, state: FSMContext):
    d = await state.get_data()
    cur = await run("INSERT INTO categories(name,parent_id) VALUES(?,?)", m.text.strip(), d.get("parent", 0))
    await state.clear()
    await alog(m.from_user.id, f"Added folder {m.text.strip()}")
    await ctcard(m, cur.lastrowid)


@ar.callback_query(F.data.startswith("ctt:"))
async def ctt(c: CallbackQuery):
    cid = int(c.data.split(":")[1])
    await run("UPDATE categories SET active=1-active WHERE id=?", cid)
    await ctcard(c, cid)


@ar.callback_query(F.data.startswith("ctr:"))
async def ctr(c: CallbackQuery, state: FSMContext):
    cid = int(c.data.split(":")[1])
    await state.set_state(A.cat_ren)
    await state.update_data(cid=cid)
    await screen(c, "✏️ নতুন নাম লিখুন:", kb([("❌ Cancel", f"ct:{cid}")]))


@ar.message(A.cat_ren, F.text)
async def cat_ren(m: Message, state: FSMContext):
    d = await state.get_data()
    await run("UPDATE categories SET name=? WHERE id=?", m.text.strip(), d["cid"])
    await state.clear()
    await alog(m.from_user.id, f"Renamed folder #{d['cid']}")
    await ctcard(m, d["cid"])


@ar.callback_query(F.data.startswith("ctm:"))
async def ctm(c: CallbackQuery):
    cid = int(c.data.split(":")[1])
    cats, items = await folder_items()
    bad = descendants(cid, cats)
    btns = [[("📂 Main (Top Level)", f"ctmp:{cid}:0", "success")]] + [[(path, f"ctmp:{cid}:{r['id']}")] for r, path in items if r["id"] not in bad]
    await screen(c, "↪️ ফোল্ডারটি কোথায় সরাতে চান?", kb(*btns, [("⬅️ Back", f"ct:{cid}")]))


@ar.callback_query(F.data.startswith("ctmp:"))
async def ctmp(c: CallbackQuery):
    _, cid, pid = c.data.split(":")
    cid, pid = int(cid), int(pid)
    cats = await fetch("SELECT * FROM categories")
    if pid in descendants(cid, cats):
        return await c.answer("❌ ফোল্ডারকে নিজের ভেতরে রাখা যায় না", show_alert=True)
    await run("UPDATE categories SET parent_id=? WHERE id=?", pid, cid)
    await alog(c.from_user.id, f"Moved folder #{cid} -> {pid}")
    await ctcard(c, cid)


@ar.callback_query(F.data.startswith("ctap:"))
async def ctap(c: CallbackQuery):
    fid = int(c.data.split(":")[1])
    cats = await fetch("SELECT * FROM categories")
    names = {r["id"]: cat_path(r["id"], cats) for r in cats}
    rows = await fetch("SELECT id,name,price,category_id FROM products WHERE COALESCE(category_id,0)!=? ORDER BY name LIMIT 40", fid)
    btns = [[(f"{r['name']} • {money(r['price'])}", f"pmv:{fid}:{r['id']}", "primary")] for r in rows]
    text = (f"📥 <b>Add Products → {esc(names.get(fid, ''))}</b>\n━━━━━━━━━━━━━━\nযে প্রোডাক্ট এই ফোল্ডারে আনতে চান তাতে চাপুন। "
            "একাধিক প্রোডাক্ট পরপর যোগ করতে পারবেন।" if rows else "✅ আর কোনো প্রোডাক্ট বাকি নেই।")
    await screen(c, text, kb(*btns, [("✅ Done", f"ct:{fid}", "success")]))


@ar.callback_query(F.data.startswith("pmv:"))
async def pmv(c: CallbackQuery):
    _, fid, pid = c.data.split(":")
    await run("UPDATE products SET category_id=? WHERE id=?", int(fid), int(pid))
    await alog(c.from_user.id, f"Moved product #{pid} to folder #{fid}")
    await c.answer("✅ যোগ হয়েছে")
    c.data = f"ctap:{fid}"
    await ctap(c)


@ar.callback_query(F.data.startswith("ctd:"))
async def ctd(c: CallbackQuery):
    cid = int(c.data.split(":")[1])
    if (await one("SELECT COUNT(*) n FROM products WHERE category_id=?", cid))["n"]:
        return await c.answer("❌ এই ফোল্ডারে প্রোডাক্ট আছে। আগে প্রোডাক্টগুলো অন্য ফোল্ডারে সরান।", show_alert=True)
    if (await one("SELECT COUNT(*) n FROM categories WHERE parent_id=?", cid))["n"]:
        return await c.answer("❌ এই ফোল্ডারে সাবফোল্ডার আছে। আগে সেগুলো সরান বা ডিলিট করুন।", show_alert=True)
    await run("DELETE FROM categories WHERE id=?", cid)
    await alog(c.from_user.id, f"Deleted folder #{cid}")
    await screen(c, "✅ ফোল্ডার ডিলিট হয়েছে", kb([("⬅️ Folders", "adm_cat")]))


# ── Users ──
@ar.callback_query(F.data == "adm_users")
async def adm_users(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await fetch("SELECT * FROM users ORDER BY joined DESC LIMIT 10")
    btns = [[(f"{'🚫' if r['banned'] else '👤'} {r['name']} ({r['id']})", f"au:{r['id']}")] for r in rows]
    await screen(c, "👥 <b>Manage Users</b> (সর্বশেষ ১০ জন)", kb(*btns, [("🔍 Search by ID/@username", "usearch")], BK_ADM))


@ar.callback_query(F.data == "usearch")
async def usearch(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.user_search)
    await screen(c, "🔍 ইউজারের ID বা @username পাঠান:", kb([("❌ Cancel", "adm_users")]))


@ar.message(A.user_search, F.text)
async def user_search(m: Message, state: FSMContext):
    q = m.text.strip().lstrip("@")
    r = await one("SELECT id FROM users WHERE id=?", int(q)) if q.isdigit() else await one(
        "SELECT id FROM users WHERE lower(username)=lower(?)", q)
    if not r:
        return await m.answer("❌ ইউজার পাওয়া যায়নি। আবার চেষ্টা করুন।")
    await state.clear()
    await ucard(m, r["id"])


async def ucard(t, uid):
    u = await one("SELECT * FROM users WHERE id=?", uid)
    oc = (await one("SELECT COUNT(*) n FROM orders WHERE user_id=?", uid))["n"]
    text = (f"👤 <b>{esc(u['name'])}</b>\n🆔 <code>{uid}</code>\n🔗 {'@' + esc(u['username']) if u['username'] else '—'}\n"
            f"💰 {money(u['balance'])}\n🛍 Orders: {oc}\n📅 {u['joined']}\n🚦 {'🚫 Banned' if u['banned'] else '✅ Active'}")
    await screen(t, text, kb([("➕ Add Balance", f"ub:add:{uid}"), ("➖ Remove Balance", f"ub:sub:{uid}")],
                             [("✅ Unban" if u["banned"] else "🚫 Ban", f"uban:{uid}")], [("⬅️ Users", "adm_users")]))


@ar.callback_query(F.data.startswith("au:"))
async def au(c: CallbackQuery):
    await ucard(c, int(c.data.split(":")[1]))


@ar.callback_query(F.data.startswith("uban:"))
async def uban(c: CallbackQuery):
    uid = int(c.data.split(":")[1])
    if is_admin(uid):
        return await c.answer("Admin কে ব্যান করা যায় না", show_alert=True)
    await run("UPDATE users SET banned=1-banned WHERE id=?", uid)
    await alog(c.from_user.id, f"Ban/Unban user {uid}")
    await ucard(c, uid)


@ar.callback_query(F.data.startswith("ub:"))
async def ub(c: CallbackQuery, state: FSMContext):
    _, mode, uid = c.data.split(":")
    await state.set_state(A.user_amt)
    await state.update_data(mode=mode, uid=int(uid))
    await screen(c, f"{'➕ যোগ' if mode == 'add' else '➖ বিয়োগ'} করার পরিমাণ লিখুন:", kb([("❌ Cancel", f"au:{uid}")]))


@ar.message(A.user_amt, F.text)
async def user_amt(m: Message, state: FSMContext):
    d = await state.get_data()
    v = num(m.text)
    if v is None or v <= 0:
        return await m.answer("❌ সঠিক পরিমাণ দিন")
    u = await one("SELECT balance FROM users WHERE id=?", d["uid"])
    if d["mode"] == "sub":
        if v > u["balance"]:
            return await m.answer("❌ ইউজারের ব্যালেন্সের চেয়ে বেশি বিয়োগ করা যাবে না")
        await adjust_balance(d["uid"], -v, "admin_sub", "Balance removed by admin")
        await notify(d["uid"], f"➖ আপনার ব্যালেন্স থেকে {money(v)} কাটা হয়েছে।")
    else:
        await adjust_balance(d["uid"], v, "admin_add", "Balance added by admin")
        await notify(d["uid"], f"➕ আপনার ব্যালেন্সে {money(v)} যোগ হয়েছে।")
    await state.clear()
    await alog(m.from_user.id, f"{d['mode']} balance {v} user {d['uid']}")
    await ucard(m, d["uid"])


# ── Deposits ──
@ar.callback_query(F.data == "adm_dep")
async def adm_dep(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await fetch("SELECT * FROM deposits WHERE status='pending' ORDER BY id")
    btns = [[(f"#{r['id']} • {money(r['amount'])} • {r['method']}", f"dp:{r['id']}")] for r in rows[:30]]
    await screen(c, f"💳 <b>Pending Deposits:</b> {len(rows)}", kb(*btns, BK_ADM))


@ar.callback_query(F.data.startswith("dp:"))
async def dp_view(c: CallbackQuery):
    r = await one("SELECT d.*, u.name FROM deposits d LEFT JOIN users u ON u.id=d.user_id WHERE d.id=?", int(c.data.split(":")[1]))
    if not r:
        return await c.answer("পাওয়া যায়নি", show_alert=True)
    text = (f"💳 <b>Deposit #{r['id']}</b>\n👤 {esc(r['name'])} (<code>{r['user_id']}</code>)\n💵 {money(r['amount'])} via {esc(r['method'])}\n"
            f"🔖 <code>{esc(r['trx_id'])}</code>\n📅 {r['created']}\n📌 {r['status']}")
    rows = [[("✅ Approve", f"dpa:{r['id']}"), ("❌ Reject", f"dpr:{r['id']}")]] if r["status"] == "pending" else []
    await screen(c, text, kb(*rows, [("⬅️ Deposits", "adm_dep")]))


@ar.callback_query(F.data.startswith("dpa:"))
async def dpa(c: CallbackQuery):
    did = int(c.data.split(":")[1])
    d = await approve_deposit(did)
    if not d:
        return await c.answer("⚠️ আগেই প্রসেস করা হয়েছে", show_alert=True)
    await alog(c.from_user.id, f"Approved deposit #{did}")
    await notify(d["user_id"], f"✅ <b>ডিপোজিট অ্যাপ্রুভ হয়েছে!</b>\n💵 {money(d['amount'])} আপনার ব্যালেন্সে যোগ হয়েছে।")
    if isinstance(d, dict) and d.get("bonus"):
        await notify(d["referrer"], f"🎁 রেফারেল বোনাস পেয়েছেন: {money(d['bonus'])}")
    await screen(c, f"✅ Deposit #{did} approved.", kb([("⬅️ Deposits", "adm_dep")]))


@ar.callback_query(F.data.startswith("dpr:"))
async def dpr(c: CallbackQuery):
    did = int(c.data.split(":")[1])
    cur = await run("UPDATE deposits SET status='rejected' WHERE id=? AND status='pending'", did)
    if cur.rowcount == 0:
        return await c.answer("⚠️ আগেই প্রসেস করা হয়েছে", show_alert=True)
    d = await one("SELECT * FROM deposits WHERE id=?", did)
    await alog(c.from_user.id, f"Rejected deposit #{did}")
    await notify(d["user_id"], f"❌ আপনার ডিপোজিট #{did} রিজেক্ট করা হয়েছে। সাপোর্টে যোগাযোগ করুন।")
    await screen(c, f"❌ Deposit #{did} rejected.", kb([("⬅️ Deposits", "adm_dep")]))


# ── Orders ──
@ar.callback_query(F.data == "adm_ord")
async def adm_ord(c: CallbackQuery):
    rows = await fetch("SELECT * FROM orders ORDER BY id DESC LIMIT 15")
    btns = [[(f"#{r['id']} {r['product_name']} • {ST.get(r['status'], r['status'])}", f"ao:{r['id']}")] for r in rows]
    pend = (await one("SELECT COUNT(*) n FROM orders WHERE status IN ('pending','processing')"))["n"]
    await screen(c, "🧾 <b>Manage Orders</b> (সর্বশেষ ১৫টি)",
                 kb([(f"⏳ Pending Orders ({pend})", "adm_pend", "danger" if pend else "primary")], *btns, BK_ADM))


@ar.callback_query(F.data.startswith("ao:"))
async def ao(c: CallbackQuery):
    r = await one("SELECT * FROM orders WHERE id=?", int(c.data.split(":")[1]))
    text = (f"🧾 <b>Order #{r['id']}</b>\n👤 <code>{r['user_id']}</code>\n💎 {esc(r['product_name'])}\n💵 {money(r['price'])}\n"
            f"📅 {r['created']}\n📌 {ST.get(r['status'], r['status'])}")
    if r["delivery"]:
        text += f"\n\n🔐 <code>{esc(r['delivery'])}</code>"
    rows = []
    if r["status"] in ("pending", "processing"):
        rows.append([("📤 Deliver", f"dlv:{r['id']}", "success")])
    rows += [[("🔄 Processing", f"aos:{r['id']}:processing"), ("✅ Completed", f"aos:{r['id']}:completed")],
             [("💸 Refund & Cancel", f"aor:{r['id']}")], [("⬅️ Orders", "adm_ord")]]
    await screen(c, text, kb(*rows))


@ar.callback_query(F.data.startswith("aos:"))
async def aos(c: CallbackQuery):
    _, oid, st = c.data.split(":")
    await run("UPDATE orders SET status=? WHERE id=? AND status!='cancelled'", st, int(oid))
    o = await one("SELECT * FROM orders WHERE id=?", int(oid))
    await alog(c.from_user.id, f"Order #{oid} -> {st}")
    await notify(o["user_id"], f"📌 অর্ডার #{oid} এর স্ট্যাটাস: {ST[st]}")
    c.data = f"ao:{oid}"
    await ao(c)


@ar.callback_query(F.data.startswith("aor:"))
async def aor(c: CallbackQuery):
    oid = int(c.data.split(":")[1])
    o = await one("SELECT * FROM orders WHERE id=?", oid)
    if o["status"] == "cancelled":
        return await c.answer("আগেই ক্যান্সেল/রিফান্ড করা হয়েছে", show_alert=True)
    await tx_block([
        ("UPDATE orders SET status='cancelled' WHERE id=?", (oid,)),
        ("UPDATE users SET balance=balance+? WHERE id=?", (o["price"], o["user_id"])),
        ("INSERT INTO transactions(user_id,type,amount,note,created) VALUES(?,?,?,?,?)",
         (o["user_id"], "refund", o["price"], f"Refund Order #{oid}", now())),
    ])
    await alog(c.from_user.id, f"Refunded order #{oid}")
    await notify(o["user_id"], f"💸 অর্ডার #{oid} ক্যান্সেল হয়েছে। {money(o['price'])} ব্যালেন্সে ফেরত দেওয়া হয়েছে।")
    c.data = f"ao:{oid}"
    await ao(c)


@ar.callback_query(F.data == "adm_pend")
async def adm_pend(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await fetch("SELECT * FROM orders WHERE status IN ('pending','processing') ORDER BY id")
    btns = [[(f"#{r['id']} {r['product_name']} • {money(r['price'])}", f"ao:{r['id']}", "danger")] for r in rows[:30]]
    text = f"⏳ <b>Pending Orders:</b> {len(rows)}\n\nঅর্ডারে চেপে <b>📤 Deliver</b> করুন।" if rows else "✅ কোনো পেন্ডিং অর্ডার নেই।"
    await screen(c, text, kb(*btns, [("⬅️ Orders", "adm_ord")]))


@ar.callback_query(F.data.startswith("dlv:"))
async def dlv(c: CallbackQuery, state: FSMContext):
    oid = int(c.data.split(":")[1])
    o = await one("SELECT o.*, u.name uname FROM orders o LEFT JOIN users u ON u.id=o.user_id WHERE o.id=?", oid)
    if not o or o["status"] not in ("pending", "processing"):
        return await c.answer("⚠️ এই অর্ডার আগেই প্রসেস হয়েছে", show_alert=True)
    await state.set_state(A.deliver)
    await state.update_data(oid=oid)
    await screen(c, f"📤 <b>Deliver Order #{oid}</b>\n━━━━━━━━━━━━━━\n👤 {esc(o['uname'])} (<code>{o['user_id']}</code>)\n"
                    f"💎 {esc(o['product_name'])} — {money(o['price'])}\n\n"
                    "ইউজারকে যা পাঠাতে চান (Email / Password / Proxy তথ্য ইত্যাদি) এখানে লিখে পাঠান।\n"
                    "সেটা সাথে সাথে ওই ইউজারের বটে চলে যাবে 👇", kb([("❌ Cancel", f"ao:{oid}")]))


@ar.message(A.deliver, F.text)
async def deliver_msg(m: Message, state: FSMContext):
    d = await state.get_data()
    oid = d["oid"]
    data = m.text.strip()
    cur = await run("UPDATE orders SET delivery=?, status='completed' WHERE id=? AND status IN ('pending','processing')", data, oid)
    await state.clear()
    if cur.rowcount == 0:
        return await m.answer("⚠️ এই অর্ডার আগেই প্রসেস হয়েছে।", reply_markup=kb([("⏳ Pending Orders", "adm_pend")]))
    o = await one("SELECT * FROM orders WHERE id=?", oid)
    await alog(m.from_user.id, f"Delivered order #{oid}")
    await notify(o["user_id"],
                 f"🎉 <b>আপনার অর্ডার ডেলিভারি হয়েছে!</b>\n━━━━━━━━━━━━━━\n🧾 Order #{oid}\n💎 {esc(o['product_name'])}\n\n"
                 f"🔐 <b>আপনার প্রোডাক্ট:</b>\n<code>{esc(data)}</code>\n\n⚠️ এটি নিরাপদ জায়গায় সংরক্ষণ করুন।",
                 kb([("🧾 My Orders", "orders")], BACK))
    await m.answer(f"✅ Order #{oid} ইউজারের কাছে পৌঁছে গেছে।", reply_markup=kb([("⏳ Pending Orders", "adm_pend")], BK_ADM))


# ── Transactions / Stats / Logs ──
@ar.callback_query(F.data == "adm_tx")
async def adm_tx(c: CallbackQuery):
    rows = await fetch("SELECT * FROM transactions ORDER BY id DESC LIMIT 25")
    text = "📊 <b>All Transactions</b> (সর্বশেষ ২৫টি)\n━━━━━━━━━━━━━━\n" + ("\n".join(
        f"{'🟢' if r['amount'] >= 0 else '🔴'} <code>{r['user_id']}</code> {'+' if r['amount'] >= 0 else '-'}{money(abs(r['amount']))} • {esc(r['type'])}\n   🕒 {r['created']}"
        for r in rows) or "কিছু নেই")
    await screen(c, text, kb(BK_ADM))


@ar.callback_query(F.data == "adm_stats")
async def adm_stats(c: CallbackQuery):
    q = lambda s, *a: one(s, *a)  # noqa
    users = (await q("SELECT COUNT(*) n FROM users"))["n"]
    banned = (await q("SELECT COUNT(*) n FROM users WHERE banned=1"))["n"]
    sales = await q("SELECT COUNT(*) n, COALESCE(SUM(price),0) s FROM orders WHERE status!='cancelled'")
    today = await q("SELECT COUNT(*) n, COALESCE(SUM(price),0) s FROM orders WHERE status!='cancelled' AND created LIKE ?", now()[:10] + "%")
    dep = await q("SELECT COALESCE(SUM(amount),0) s FROM deposits WHERE status='approved'")
    pend = (await q("SELECT COUNT(*) n FROM deposits WHERE status='pending'"))["n"]
    prods = (await q("SELECT COUNT(*) n FROM products"))["n"]
    stock = (await q("SELECT COUNT(*) n FROM stock WHERE sold=0"))["n"]
    bal = (await q("SELECT COALESCE(SUM(balance),0) s FROM users"))["s"]
    text = (f"📈 <b>Statistics</b>\n━━━━━━━━━━━━━━\n👥 Users: {users} (🚫 {banned})\n🛍 Total Sales: {sales['n']} • {money(sales['s'])}\n"
            f"📅 Today: {today['n']} • {money(today['s'])}\n📥 Total Deposits: {money(dep['s'])}\n⏳ Pending Deposits: {pend}\n"
            f"📦 Products: {prods} • Stock: {stock}\n💰 Users' Total Balance: {money(bal)}")
    await screen(c, text, kb(BK_ADM))


@ar.callback_query(F.data == "adm_logs")
async def adm_logs(c: CallbackQuery):
    rows = await fetch("SELECT * FROM admin_logs ORDER BY id DESC LIMIT 20")
    text = "📝 <b>Admin Activity Logs</b>\n━━━━━━━━━━━━━━\n" + ("\n".join(
        f"• <code>{r['admin_id']}</code> {esc(r['action'])}\n  🕒 {r['created']}" for r in rows) or "কিছু নেই")
    await screen(c, text, kb(BK_ADM))


# ── Broadcast ──
@ar.callback_query(F.data == "adm_bc")
async def adm_bc(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.bc)
    await screen(c, "📢 <b>Broadcast</b>\n\nযে মেসেজ (টেক্সট/ছবি) সবাইকে পাঠাতে চান সেটি পাঠান:", kb([("❌ Cancel", "adm")]))


@ar.message(A.bc)
async def bc_msg(m: Message, state: FSMContext):
    await state.update_data(cid=m.chat.id, mid=m.message_id)
    await state.set_state(A.bc_ok)
    n = (await one("SELECT COUNT(*) n FROM users WHERE banned=0"))["n"]
    await m.answer(f"⬆️ এই মেসেজটি <b>{n}</b> জন ইউজারকে পাঠানো হবে। নিশ্চিত?", parse_mode=ParseMode.HTML,
                   reply_markup=kb([("✅ Send", "bcok"), ("❌ Cancel", "adm")]))


async def broadcast(cid, mid, admin_id):
    users = await fetch("SELECT id FROM users WHERE banned=0")
    ok = fail = 0
    for u in users:
        for _ in range(2):
            try:
                await bot.copy_message(u["id"], cid, mid)
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except Exception:
                fail += 1
                break
        await asyncio.sleep(0.05)
    await notify(admin_id, f"📢 Broadcast শেষ।\n✅ Sent: {ok}\n❌ Failed: {fail}")


@ar.callback_query(A.bc_ok, F.data == "bcok")
async def bc_ok(c: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    await state.clear()
    await alog(c.from_user.id, "Sent broadcast")
    asyncio.create_task(broadcast(d["cid"], d["mid"], c.from_user.id))
    await screen(c, "📢 Broadcast শুরু হয়েছে। শেষ হলে রিপোর্ট পাবেন।", kb(BK_ADM))


# ── Payment methods ──
@ar.callback_query(F.data == "adm_pm")
async def adm_pm(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await fetch("SELECT * FROM payment_methods ORDER BY id")
    btns = [[(f"{'🟢' if r['active'] else '🔴'} {r['name']}", f"pm:{r['id']}")] for r in rows]
    await screen(c, "💱 <b>Payment Methods</b>", kb(*btns, [("➕ Add Method", "pmnew")], BK_ADM))


async def pmcard(t, pid):
    r = await one("SELECT * FROM payment_methods WHERE id=?", pid)
    await screen(t, f"💳 <b>{esc(r['name'])}</b>\n📲 <code>{esc(r['number'])}</code>\nStatus: {'🟢 Active' if r['active'] else '🔴 Off'}",
                 kb([("👁 On/Off", f"pmt:{pid}")], [("✏️ Name", f"pme:name:{pid}"), ("📲 Number/Info", f"pme:number:{pid}")],
                    [("🗑 Delete", f"pmd:{pid}")], [("⬅️ Back", "adm_pm")]))


@ar.callback_query(F.data.startswith("pm:"))
async def pm_view(c: CallbackQuery):
    await pmcard(c, int(c.data.split(":")[1]))


@ar.callback_query(F.data.startswith("pmt:"))
async def pmt(c: CallbackQuery):
    pid = int(c.data.split(":")[1])
    await run("UPDATE payment_methods SET active=1-active WHERE id=?", pid)
    await alog(c.from_user.id, f"Toggled payment method #{pid}")
    await pmcard(c, pid)


@ar.callback_query(F.data.startswith("pmd:"))
async def pmd(c: CallbackQuery):
    await run("DELETE FROM payment_methods WHERE id=?", int(c.data.split(":")[1]))
    await alog(c.from_user.id, "Deleted payment method")
    await screen(c, "✅ ডিলিট হয়েছে", kb([("⬅️ Back", "adm_pm")]))


@ar.callback_query(F.data.startswith("pme:"))
async def pme(c: CallbackQuery, state: FSMContext):
    _, f, pid = c.data.split(":")
    await state.set_state(A.pm_edit)
    await state.update_data(f=f, pid=int(pid))
    await screen(c, "✏️ নতুন মান লিখুন:", kb([("❌ Cancel", f"pm:{pid}")]))


@ar.message(A.pm_edit, F.text)
async def pm_edit(m: Message, state: FSMContext):
    d = await state.get_data()
    col = "name" if d["f"] == "name" else "number"
    await run(f"UPDATE payment_methods SET {col}=? WHERE id=?", m.text.strip(), d["pid"])
    await state.clear()
    await alog(m.from_user.id, f"Edited payment method #{d['pid']} {col}")
    await pmcard(m, d["pid"])


@ar.callback_query(F.data == "pmnew")
async def pmnew(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.pm_name)
    await screen(c, "মেথডের নাম লিখুন (যেমন: Upay):", kb([("❌ Cancel", "adm_pm")]))


@ar.message(A.pm_name, F.text)
async def pm_n(m: Message, state: FSMContext):
    await state.update_data(name=m.text.strip())
    await state.set_state(A.pm_num)
    await m.answer("নাম্বার/ইনস্ট্রাকশন লিখুন:")


@ar.message(A.pm_num, F.text)
async def pm_nu(m: Message, state: FSMContext):
    d = await state.get_data()
    await run("INSERT INTO payment_methods(name,number) VALUES(?,?)", d["name"], m.text.strip())
    await state.clear()
    await alog(m.from_user.id, f"Added payment method {d['name']}")
    await m.answer("✅ যুক্ত হয়েছে", reply_markup=kb([("⬅️ Payment Methods", "adm_pm")]))


# ── Settings ──
SET_LABELS = {"welcome_text": "Welcome Message", "bot_name": "Bot Name", "logo": "Welcome Logo/Banner",
              "support_contact": "Support Contact", "ref_percent": "Referral % (deposit bonus)", "min_deposit": "Min Deposit"}


@ar.callback_query(F.data == "adm_set")
async def adm_set(c: CallbackQuery, state: FSMContext):
    await state.clear()
    mnt = await S("maintenance") == "1"
    dm = await S("delivery_mode")
    text = (f"⚙️ <b>Bot Settings</b>\n━━━━━━━━━━━━━━\n🤖 Name: {esc(await S('bot_name'))}\n"
            f"🎁 Referral: {esc(await S('ref_percent'))}%\n💰 Min Deposit: {esc(await S('min_deposit'))}\n"
            f"🖼 Logo: {'✅ Set' if await S('logo') else '—'}\n🛠 Maintenance: {'🔴 ON' if mnt else '🟢 OFF'}")
    await screen(c, text, kb(
        [("👋 Welcome Msg", "set:welcome_text"), ("🤖 Bot Name", "set:bot_name")],
        [("🖼 Logo", "set:logo"), ("📞 Support", "adm_sup")],
        [("🎁 Referral %", "set:ref_percent"), ("💰 Min Deposit", "set:min_deposit")],
        [(f"🚚 Delivery: {'MANUAL → AUTO' if dm == 'manual' else 'AUTO → MANUAL'}", "dmode", "success")],
        [(f"🛠 Maintenance: {'ON → OFF' if mnt else 'OFF → ON'}", "mnt")], BK_ADM))


@ar.callback_query(F.data == "mnt")
async def mnt(c: CallbackQuery, state: FSMContext):
    new = "0" if await S("maintenance") == "1" else "1"
    await set_S("maintenance", new)
    await alog(c.from_user.id, f"Maintenance -> {new}")
    await adm_set(c, state)


@ar.callback_query(F.data == "dmode")
async def dmode(c: CallbackQuery, state: FSMContext):
    new = "auto" if (await S("delivery_mode")) == "manual" else "manual"
    await set_S("delivery_mode", new)
    await alog(c.from_user.id, f"Global delivery mode -> {new}")
    await adm_set(c, state)


@ar.callback_query(F.data.startswith("set:"))
async def set_start(c: CallbackQuery, state: FSMContext):
    key = c.data.split(":")[1]
    await state.set_state(A.setting)
    await state.update_data(key=key)
    hint = {"welcome_text": "\n\nপ্লেসহোল্ডার: <code>{name}</code> = ইউজারের নাম, <code>{bot}</code> = বটের নাম। বোল্ড/ইটালিক ফরম্যাটিং কাজ করবে।",
            "logo": "\n\n🖼 ছবি পাঠান। (সরাতে <code>remove</code> লিখুন)"}.get(key, "")
    await screen(c, f"✏️ <b>{SET_LABELS[key]}</b> এর নতুন মান পাঠান।{hint}", kb([("❌ Cancel", "adm_set")]))


@ar.message(A.setting, F.photo)
async def set_photo(m: Message, state: FSMContext):
    d = await state.get_data()
    if d["key"] != "logo":
        return await m.answer("❌ টেক্সট পাঠান")
    await set_S("logo", m.photo[-1].file_id)
    await state.clear()
    await alog(m.from_user.id, "Changed logo")
    await m.answer("✅ লোগো আপডেট হয়েছে", reply_markup=kb([("⬅️ Settings", "adm_set")]))


@ar.message(A.setting, F.text)
async def set_text(m: Message, state: FSMContext):
    key = (await state.get_data())["key"]
    val = m.text.strip()
    if key == "logo":
        if val.lower() != "remove":
            return await m.answer("🖼 ছবি পাঠান বা remove লিখুন")
        val = ""
    elif key in ("ref_percent", "min_deposit"):
        n = num(val)
        if n is None or n < 0 or (key == "ref_percent" and n > 100):
            return await m.answer("❌ সঠিক সংখ্যা দিন")
        val = str(n).rstrip("0").rstrip(".") if "." in str(n) else str(n)
    elif key == "welcome_text":
        val = m.html_text
    elif key == "bot_name":
        with suppress(Exception):
            await bot.set_my_name(val[:64])
    await set_S(key, val)
    await state.clear()
    await alog(m.from_user.id, f"Changed setting {key}")
    await m.answer("✅ আপডেট হয়েছে", reply_markup=kb([("⬅️ Settings", "adm_set")]))


# ── Button Settings (মেইন মেনু কাস্টমাইজ) ──
STY = {"primary": "🔵 Blue", "success": "🟢 Green", "danger": "🔴 Red", "": "⚪ Default"}


async def btn_rows():
    return await fetch("SELECT * FROM menu_buttons ORDER BY pos, id")


async def label_error(label, exclude_id=0):
    if not label or len(label) > 30:
        return "❌ নাম ১ থেকে ৩০ অক্ষরের মধ্যে হতে হবে।"
    for r in await btn_rows():
        if r["id"] != exclude_id and r["label"].upper() == label.upper():
            return "❌ এই নামে আরেকটি বাটন আছে। অন্য নাম দিন।"
    return None


@ar.callback_query(F.data == "adm_btn")
async def adm_btn(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await btn_rows()
    btns = [[(("" if r["enabled"] else "🙈 ") + r["label"], f"bt:{r['id']}", r["style"] or "")] for r in rows]
    text = ("🎛 <b>Button Settings</b>\n━━━━━━━━━━━━━━\nবাটনে চাপলে নাম, রঙ, অবস্থান ও লুকানো/দেখানো বদলাতে পারবেন।\n"
            "🙈 = লুকানো বাটন\n\nℹ️ ইউজাররা <code>/start</code> দিলে নতুন মেনু পাবে।")
    await screen(c, text, kb(*btns, [("➕ Add New Button", "btnew")], [("🔄 Reset to Default", "btreset", "danger")], BK_ADM))


async def btcard(t, bid):
    r = await one("SELECT * FROM menu_buttons WHERE id=?", bid)
    if not r:
        return await screen(t, "❌ বাটন পাওয়া যায়নি", kb([("⬅️ Buttons", "adm_btn")]))
    kind = {"builtin": "⚙️ Built-in", "link": "🔗 Link", "text": "📝 Message"}[r["kind"]]
    text = (f"🎛 <b>{esc(r['label'])}</b>\n━━━━━━━━━━━━━━\nType: {kind}\nColor: {STY[r['style'] or '']}\n"
            f"Status: {'👁 Visible' if r['enabled'] else '🙈 Hidden'}\n"
            f"Layout: {'নিজের সারিতে' if r['newline'] else 'আগের বাটনের পাশে'}")
    if r["kind"] != "builtin":
        text += f"\n📎 {esc((r['value'] or '')[:200])}"
    rows = [[("✏️ Rename", f"bte:label:{bid}"), ("🎨 Color", f"btc:{bid}")],
            [("👁 Show/Hide", f"btv:{bid}"), ("↔️ Row Layout", f"btr:{bid}")],
            [("⬆️ Move Up", f"btu:{bid}"), ("⬇️ Move Down", f"btd:{bid}")]]
    if r["kind"] != "builtin":
        rows.append([("✏️ Edit Content", f"bte:value:{bid}")])
    rows.append([("🗑 Delete", f"btx:{bid}")])
    rows.append([("⬅️ Buttons", "adm_btn")])
    await screen(t, text, kb(*rows))


@ar.callback_query(F.data.startswith("bt:"))
async def bt_view(c: CallbackQuery):
    await btcard(c, int(c.data.split(":")[1]))


@ar.callback_query(F.data.startswith("btv:"))
async def btv(c: CallbackQuery):
    bid = int(c.data.split(":")[1])
    await run("UPDATE menu_buttons SET enabled=1-enabled WHERE id=?", bid)
    await alog(c.from_user.id, f"Toggled menu button #{bid}")
    await btcard(c, bid)


@ar.callback_query(F.data.startswith("btr:"))
async def btr(c: CallbackQuery):
    bid = int(c.data.split(":")[1])
    await run("UPDATE menu_buttons SET newline=1-newline WHERE id=?", bid)
    await btcard(c, bid)


@ar.callback_query(F.data.startswith("btc:"))
async def btc(c: CallbackQuery):
    bid = int(c.data.split(":")[1])
    await screen(c, "🎨 রঙ বেছে নিন:", kb(
        [("🔵 Blue", f"bts:{bid}:primary", "primary"), ("🟢 Green", f"bts:{bid}:success", "success")],
        [("🔴 Red", f"bts:{bid}:danger", "danger"), ("⚪ Default", f"bts:{bid}:none", "")],
        [("⬅️ Back", f"bt:{bid}")]))


@ar.callback_query(F.data.startswith("bts:"))
async def bts(c: CallbackQuery):
    _, bid, stl = c.data.split(":")
    await run("UPDATE menu_buttons SET style=? WHERE id=?", "" if stl == "none" else stl, int(bid))
    await alog(c.from_user.id, f"Changed color of menu button #{bid}")
    await btcard(c, int(bid))


async def btn_move(c, bid, d):
    ids = [r["id"] for r in await btn_rows()]
    i = ids.index(bid)
    j = i + d
    if 0 <= j < len(ids):
        ids[i], ids[j] = ids[j], ids[i]
        await tx_block([("UPDATE menu_buttons SET pos=? WHERE id=?", (n, x)) for n, x in enumerate(ids)])
    await btcard(c, bid)


@ar.callback_query(F.data.startswith("btu:"))
async def btu(c: CallbackQuery):
    await btn_move(c, int(c.data.split(":")[1]), -1)


@ar.callback_query(F.data.startswith("btd:"))
async def btd(c: CallbackQuery):
    await btn_move(c, int(c.data.split(":")[1]), 1)


@ar.callback_query(F.data.startswith("btx:"))
async def btx(c: CallbackQuery):
    bid = int(c.data.split(":")[1])
    await screen(c, "⚠️ বাটনটি ডিলিট করবেন?\n(পরে <b>Reset to Default</b> দিলে মূল বাটনগুলো ফিরে পাবেন)",
                 kb([("🗑 Yes, Delete", f"btxok:{bid}"), ("❌ No", f"bt:{bid}")]))


@ar.callback_query(F.data.startswith("btxok:"))
async def btxok(c: CallbackQuery):
    bid = int(c.data.split(":")[1])
    await run("DELETE FROM menu_buttons WHERE id=?", bid)
    await alog(c.from_user.id, f"Deleted menu button #{bid}")
    await screen(c, "✅ বাটন ডিলিট হয়েছে", kb([("⬅️ Buttons", "adm_btn")]))


@ar.callback_query(F.data == "btreset")
async def btreset(c: CallbackQuery):
    await screen(c, "⚠️ সব বাটন (কাস্টম বাটন সহ) ডিফল্টে ফিরে যাবে। নিশ্চিত?",
                 kb([("✅ Yes, Reset", "btresetok"), ("❌ No", "adm_btn")]))


@ar.callback_query(F.data == "btresetok")
async def btresetok(c: CallbackQuery, state: FSMContext):
    await run("DELETE FROM menu_buttons")
    await seed_buttons()
    await alog(c.from_user.id, "Reset menu buttons")
    await adm_btn(c, state)


@ar.callback_query(F.data.startswith("bte:"))
async def bte(c: CallbackQuery, state: FSMContext):
    _, f, bid = c.data.split(":")
    await state.set_state(A.btn_edit)
    await state.update_data(f=f, bid=int(bid))
    p = ("✏️ নতুন নাম লিখুন (ইমোজি দিতে পারেন; ইংরেজি লেখা অটো বোল্ড ফন্টে হবে):" if f == "label"
         else "✏️ নতুন লিংক (https://… বা @username) অথবা মেসেজ লিখুন:")
    await screen(c, p, kb([("❌ Cancel", f"bt:{bid}")]))


@ar.message(A.btn_edit, F.text)
async def btn_edit(m: Message, state: FSMContext):
    d = await state.get_data()
    r = await one("SELECT * FROM menu_buttons WHERE id=?", d["bid"])
    if not r:
        await state.clear()
        return await m.answer("❌ বাটন পাওয়া যায়নি")
    if d["f"] == "label":
        label = m.text.strip()
        err = await label_error(label, r["id"])
        if err:
            return await m.answer(err)
        await run("UPDATE menu_buttons SET label=? WHERE id=?", label, r["id"])
    else:
        if r["kind"] == "link":
            val = norm_url(m.text)
            if not val:
                return await m.answer("❌ সঠিক লিংক দিন (https://… বা @username)")
        else:
            val = m.html_text
        await run("UPDATE menu_buttons SET value=? WHERE id=?", val, r["id"])
    await state.clear()
    await alog(m.from_user.id, f"Edited menu button #{r['id']} {d['f']}")
    await btcard(m, r["id"])


@ar.callback_query(F.data == "btnew")
async def btnew(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.btn_label)
    await screen(c, "➕ <b>New Button</b>\n\nবাটনের নাম লিখুন (যেমন: 📢 Join Channel):", kb([("❌ Cancel", "adm_btn")]))


@ar.message(A.btn_label, F.text)
async def btn_l(m: Message, state: FSMContext):
    label = m.text.strip()
    err = await label_error(label)
    if err:
        return await m.answer(err)
    await state.update_data(label=label)
    await state.set_state(A.btn_kind)
    await m.answer("বাটনে চাপলে কী হবে?", reply_markup=kb(
        [("🔗 Open Link", "btk:link", "primary"), ("📝 Show Message", "btk:text", "success")],
        [("❌ Cancel", "adm_btn")]))


@ar.callback_query(A.btn_kind, F.data.startswith("btk:"))
async def btn_k(c: CallbackQuery, state: FSMContext):
    kind = c.data.split(":")[1]
    await state.update_data(kind=kind)
    await state.set_state(A.btn_value)
    p = "🔗 লিংক পাঠান (https://… বা @username):" if kind == "link" else "📝 যে মেসেজ দেখাতে চান তা লিখুন:"
    await screen(c, p, kb([("❌ Cancel", "adm_btn")]))


@ar.message(A.btn_value, F.text)
async def btn_v(m: Message, state: FSMContext):
    d = await state.get_data()
    if d["kind"] == "link":
        val = norm_url(m.text)
        if not val:
            return await m.answer("❌ সঠিক লিংক দিন (https://… বা @username)")
    else:
        val = m.html_text
    pos = (await one("SELECT COALESCE(MAX(pos),0)+1 n FROM menu_buttons"))["n"]
    cur = await run("INSERT INTO menu_buttons(key,label,style,enabled,pos,newline,kind,value) VALUES(NULL,?,?,1,?,1,?,?)",
                    d["label"], "primary", pos, d["kind"], val)
    await state.clear()
    await alog(m.from_user.id, f"Added menu button {d['label']}")
    await btcard(m, cur.lastrowid)


# ── Support Buttons ──
async def sup_rows():
    return await fetch("SELECT * FROM support_buttons ORDER BY pos, id")


@ar.callback_query(F.data == "adm_sup")
async def adm_sup(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await sup_rows()
    btns = [[(("" if r["enabled"] else "🙈 ") + r["label"], f"sp:{r['id']}", r["style"] or "")] for r in rows]
    text = ("📞 <b>Support Buttons</b>\n━━━━━━━━━━━━━━\nইউজার Support চাপলে নিচের মেসেজ ও বাটনগুলো দেখবে।\n\n"
            f"📝 <b>বর্তমান মেসেজ:</b>\n{await S('support_text')}\n\n🙈 = লুকানো বাটন")
    await screen(c, text, kb(*btns, [("📝 Edit Message Text", "supt")], [("➕ Add Support Button", "supnew")], BK_ADM))


async def spcard(t, sid):
    r = await one("SELECT * FROM support_buttons WHERE id=?", sid)
    if not r:
        return await screen(t, "❌ বাটন পাওয়া যায়নি", kb([("⬅️ Support", "adm_sup")]))
    text = (f"📞 <b>{esc(r['label'])}</b>\n━━━━━━━━━━━━━━\n🔗 {esc(r['url'])}\nColor: {STY[r['style'] or '']}\n"
            f"Status: {'👁 Visible' if r['enabled'] else '🙈 Hidden'}")
    await screen(t, text, kb([("✏️ Rename", f"spe:label:{sid}"), ("🔗 Edit Link", f"spe:url:{sid}")],
                             [("🎨 Color", f"spc:{sid}"), ("👁 Show/Hide", f"spv:{sid}")],
                             [("⬆️ Move Up", f"spu:{sid}"), ("⬇️ Move Down", f"spd:{sid}")],
                             [("🗑 Delete", f"spx:{sid}")], [("⬅️ Support", "adm_sup")]))


@ar.callback_query(F.data.startswith("sp:"))
async def sp_view(c: CallbackQuery):
    await spcard(c, int(c.data.split(":")[1]))


@ar.callback_query(F.data.startswith("spv:"))
async def spv(c: CallbackQuery):
    sid = int(c.data.split(":")[1])
    await run("UPDATE support_buttons SET enabled=1-enabled WHERE id=?", sid)
    await alog(c.from_user.id, f"Toggled support button #{sid}")
    await spcard(c, sid)


@ar.callback_query(F.data.startswith("spc:"))
async def spc(c: CallbackQuery):
    sid = int(c.data.split(":")[1])
    await screen(c, "🎨 রঙ বেছে নিন:", kb(
        [("🔵 Blue", f"spcs:{sid}:primary", "primary"), ("🟢 Green", f"spcs:{sid}:success", "success")],
        [("🔴 Red", f"spcs:{sid}:danger", "danger"), ("⚪ Default", f"spcs:{sid}:none", "")],
        [("⬅️ Back", f"sp:{sid}")]))


@ar.callback_query(F.data.startswith("spcs:"))
async def spcs(c: CallbackQuery):
    _, sid, stl = c.data.split(":")
    await run("UPDATE support_buttons SET style=? WHERE id=?", "" if stl == "none" else stl, int(sid))
    await spcard(c, int(sid))


async def sup_move(c, sid, d):
    ids = [r["id"] for r in await sup_rows()]
    i = ids.index(sid)
    j = i + d
    if 0 <= j < len(ids):
        ids[i], ids[j] = ids[j], ids[i]
        await tx_block([("UPDATE support_buttons SET pos=? WHERE id=?", (n, x)) for n, x in enumerate(ids)])
    await spcard(c, sid)


@ar.callback_query(F.data.startswith("spu:"))
async def spu(c: CallbackQuery):
    await sup_move(c, int(c.data.split(":")[1]), -1)


@ar.callback_query(F.data.startswith("spd:"))
async def spd(c: CallbackQuery):
    await sup_move(c, int(c.data.split(":")[1]), 1)


@ar.callback_query(F.data.startswith("spx:"))
async def spx(c: CallbackQuery):
    sid = c.data.split(":")[1]
    await screen(c, "⚠️ এই Support বাটন ডিলিট করবেন?", kb([("🗑 Yes, Delete", f"spxok:{sid}"), ("❌ No", f"sp:{sid}")]))


@ar.callback_query(F.data.startswith("spxok:"))
async def spxok(c: CallbackQuery, state: FSMContext):
    await run("DELETE FROM support_buttons WHERE id=?", int(c.data.split(":")[1]))
    await alog(c.from_user.id, "Deleted support button")
    await adm_sup(c, state)


@ar.callback_query(F.data == "supt")
async def supt(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.sup_text)
    await screen(c, "📝 Support পেজের উপরের মেসেজ লিখুন (যেমন: <b>Contact us for any help:</b>)।\n"
                    "বোল্ড/ইটালিক ফরম্যাটিং ও ইমোজি কাজ করবে।", kb([("❌ Cancel", "adm_sup")]))


@ar.message(A.sup_text, F.text)
async def sup_text(m: Message, state: FSMContext):
    await set_S("support_text", m.html_text)
    await state.clear()
    await alog(m.from_user.id, "Changed support text")
    await m.answer("✅ আপডেট হয়েছে", reply_markup=kb([("⬅️ Support", "adm_sup")]))


@ar.callback_query(F.data.startswith("spe:"))
async def spe(c: CallbackQuery, state: FSMContext):
    _, f, sid = c.data.split(":")
    await state.set_state(A.sup_edit)
    await state.update_data(f=f, sid=int(sid))
    p = "✏️ নতুন নাম লিখুন (ইমোজি সহ):" if f == "label" else "🔗 নতুন লিংক পাঠান (@username, https://t.me/…, https://wa.me/…):"
    await screen(c, p, kb([("❌ Cancel", f"sp:{sid}")]))


@ar.message(A.sup_edit, F.text)
async def sup_edit(m: Message, state: FSMContext):
    d = await state.get_data()
    if d["f"] == "label":
        label = m.text.strip()
        if not label or len(label) > 30:
            return await m.answer("❌ নাম ১ থেকে ৩০ অক্ষরের মধ্যে হতে হবে।")
        await run("UPDATE support_buttons SET label=? WHERE id=?", label, d["sid"])
    else:
        url = norm_url(m.text)
        if not url:
            return await m.answer("❌ সঠিক লিংক দিন (@username, https://t.me/…, https://wa.me/…)")
        await run("UPDATE support_buttons SET url=? WHERE id=?", url, d["sid"])
    await state.clear()
    await alog(m.from_user.id, f"Edited support button #{d['sid']} {d['f']}")
    await spcard(m, d["sid"])


@ar.callback_query(F.data == "supnew")
async def supnew(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.sup_label)
    await screen(c, "➕ <b>New Support Button</b>\n\nবাটনের নাম লিখুন (যেমন: 🙋 Owner Support, 💻 Live Support, 🤖 Bot Support):",
                 kb([("❌ Cancel", "adm_sup")]))


@ar.message(A.sup_label, F.text)
async def sup_l(m: Message, state: FSMContext):
    label = m.text.strip()
    if not label or len(label) > 30:
        return await m.answer("❌ নাম ১ থেকে ৩০ অক্ষরের মধ্যে হতে হবে।")
    await state.update_data(label=label)
    await state.set_state(A.sup_url)
    await m.answer("🔗 এবার লিংক পাঠান (@username, https://t.me/…, https://wa.me/…):")


@ar.message(A.sup_url, F.text)
async def sup_u(m: Message, state: FSMContext):
    url = norm_url(m.text)
    if not url:
        return await m.answer("❌ সঠিক লিংক দিন (@username, https://t.me/…, https://wa.me/…)")
    await state.update_data(url=url)
    await state.set_state(A.sup_color)
    await m.answer("🎨 বাটনের রঙ বেছে নিন:", reply_markup=kb(
        [("🔵 Blue", "spn:primary", "primary"), ("🟢 Green", "spn:success", "success")],
        [("🔴 Red", "spn:danger", "danger"), ("⚪ Default", "spn:none", "")]))


@ar.callback_query(A.sup_color, F.data.startswith("spn:"))
async def sup_c(c: CallbackQuery, state: FSMContext):
    stl = c.data.split(":")[1]
    d = await state.get_data()
    pos = (await one("SELECT COALESCE(MAX(pos),0)+1 n FROM support_buttons"))["n"]
    cur = await run("INSERT INTO support_buttons(label,url,style,enabled,pos) VALUES(?,?,?,1,?)",
                    d["label"], d["url"], "" if stl == "none" else stl, pos)
    await state.clear()
    await alog(c.from_user.id, f"Added support button {d['label']}")
    await spcard(c, cur.lastrowid)


# ── Force Join Channels ──
@ar.callback_query(F.data == "adm_fj")
async def adm_fj(c: CallbackQuery, state: FSMContext):
    await state.clear()
    rows = await fetch("SELECT * FROM channels ORDER BY id")
    btns = [[(("🟢 " if r["active"] else "🔴 ") + r["title"], f"fjc:{r['id']}", "success" if r["active"] else "danger")] for r in rows]
    text = ("🔒 <b>Force Join Channels</b>\n━━━━━━━━━━━━━━\nএখানে যে চ্যানেল যোগ করবেন, ইউজার সেগুলোতে জয়েন না করলে বট ব্যবহার করতে পারবে না।\n\n"
            f"📢 মোট চ্যানেল: {len(rows)}\n⚠️ বটকে প্রতিটি চ্যানেলে <b>Admin</b> বানাতে হবে।")
    await screen(c, text, kb(*btns, [("➕ Add Channel", "fjnew")], BK_ADM))


async def fjcard(t, fid):
    r = await one("SELECT * FROM channels WHERE id=?", fid)
    if not r:
        return await screen(t, "❌ চ্যানেল পাওয়া যায়নি", kb([("⬅️ Channels", "adm_fj")]))
    text = (f"📢 <b>{esc(r['title'])}</b>\n━━━━━━━━━━━━━━\n🆔 <code>{r['chat_id']}</code>\n🔗 {esc(r['link']) or '—'}\n"
            f"Status: {'🟢 Active' if r['active'] else '🔴 Off'}")
    await screen(t, text, kb([("👁 On/Off", f"fjt:{fid}"), ("🔗 Edit Link", f"fje:{fid}")],
                             [("🔍 Test Bot Access", f"fjtest:{fid}"), ("🗑 Remove", f"fjd:{fid}")],
                             [("⬅️ Channels", "adm_fj")]))


@ar.callback_query(F.data.startswith("fjc:"))
async def fjc(c: CallbackQuery):
    await fjcard(c, int(c.data.split(":")[1]))


@ar.callback_query(F.data.startswith("fjt:"))
async def fjt(c: CallbackQuery):
    fid = int(c.data.split(":")[1])
    await run("UPDATE channels SET active=1-active WHERE id=?", fid)
    await alog(c.from_user.id, f"Toggled force-join channel #{fid}")
    await fjcard(c, fid)


@ar.callback_query(F.data.startswith("fjd:"))
async def fjd(c: CallbackQuery, state: FSMContext):
    fid = int(c.data.split(":")[1])
    await run("DELETE FROM channels WHERE id=?", fid)
    await alog(c.from_user.id, f"Removed force-join channel #{fid}")
    await adm_fj(c, state)


@ar.callback_query(F.data.startswith("fjtest:"))
async def fjtest(c: CallbackQuery):
    r = await one("SELECT * FROM channels WHERE id=?", int(c.data.split(":")[1]))
    try:
        me = await bot.me()
        cm = await bot.get_chat_member(r["chat_id"], me.id)
        ok = _status(cm) in ("administrator", "creator")
        await c.answer("✅ বট এই চ্যানেলে Admin আছে।" if ok else "❌ বট Admin নয়! চ্যানেলে বটকে Admin বানান।", show_alert=True)
    except Exception as e:
        await c.answer("❌ চ্যানেল অ্যাক্সেস করা যাচ্ছে না: " + str(e)[:120], show_alert=True)


@ar.callback_query(F.data.startswith("fje:"))
async def fje(c: CallbackQuery, state: FSMContext):
    fid = int(c.data.split(":")[1])
    await state.set_state(A.fj_link)
    await state.update_data(fid=fid)
    await screen(c, "🔗 চ্যানেলের জয়েন লিংক পাঠান (https://t.me/… বা @username):", kb([("❌ Cancel", f"fjc:{fid}")]))


@ar.message(A.fj_link, F.text)
async def fj_link(m: Message, state: FSMContext):
    url = norm_url(m.text)
    if not url:
        return await m.answer("❌ সঠিক লিংক দিন (https://t.me/… বা @username)")
    d = await state.get_data()
    await run("UPDATE channels SET link=? WHERE id=?", url, d["fid"])
    await state.clear()
    await alog(m.from_user.id, f"Edited force-join link #{d['fid']}")
    await fjcard(m, d["fid"])


@ar.callback_query(F.data == "fjnew")
async def fjnew(c: CallbackQuery, state: FSMContext):
    await state.set_state(A.fj_add)
    await screen(c, "➕ <b>Add Channel</b>\n\nনিচের যেকোনো একটি পাঠান:\n• চ্যানেলের <code>@username</code> বা <code>t.me/…</code> লিংক\n"
                    "• Channel ID (<code>-100…</code>)\n• চ্যানেল থেকে যেকোনো একটি পোস্ট <b>ফরওয়ার্ড</b> করুন (প্রাইভেট চ্যানেলের জন্য সহজ)\n\n"
                    "⚠️ আগে বটকে ওই চ্যানেলে <b>Admin</b> বানান।", kb([("❌ Cancel", "adm_fj")]))


@ar.message(A.fj_add)
async def fj_add(m: Message, state: FSMContext):
    ref = None
    fo = getattr(m, "forward_origin", None)
    if fo is not None and getattr(fo, "chat", None):
        ref = fo.chat.id
    elif m.text:
        t = m.text.strip()
        if "t.me/" in t:
            u = t.split("t.me/", 1)[1].split("/")[0].split("?")[0]
            if u.startswith("+") or u == "joinchat":
                return await m.answer("❌ প্রাইভেট ইনভাইট লিংক থেকে চ্যানেল চেনা যায় না। চ্যানেল থেকে একটি পোস্ট ফরওয়ার্ড করুন, অথবা Channel ID (-100…) দিন।")
            ref = "@" + u
        elif t.startswith("@"):
            ref = t
        elif t.lstrip("-").isdigit():
            ref = int(t)
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,}", t):
            ref = "@" + t
    if ref is None:
        return await m.answer("❌ বুঝতে পারিনি। @username, লিংক, Channel ID অথবা ফরওয়ার্ড করা পোস্ট পাঠান।")
    try:
        chat = await bot.get_chat(ref)
    except Exception:
        return await m.answer("❌ চ্যানেল পাওয়া যায়নি। বটকে আগে ওই চ্যানেলে Admin বানিয়ে আবার চেষ্টা করুন।")
    try:
        me = await bot.me()
        ok = _status(await bot.get_chat_member(chat.id, me.id)) in ("administrator", "creator")
    except Exception:
        ok = False
    if not ok:
        return await m.answer("⚠️ বট এই চ্যানেলে Admin নয়। আগে বটকে Admin বানান, তারপর আবার পাঠান।")
    if await one("SELECT 1 FROM channels WHERE chat_id=?", chat.id):
        return await m.answer("⚠️ এই চ্যানেল আগেই যোগ করা আছে।")
    link = f"https://t.me/{chat.username}" if chat.username else ""
    if not link:
        with suppress(Exception):
            link = (await bot.create_chat_invite_link(chat.id)).invite_link
    if not link:
        link = getattr(chat, "invite_link", None) or ""
    cur = await run("INSERT INTO channels(chat_id,title,link,active) VALUES(?,?,?,1)", chat.id, chat.title or str(chat.id), link)
    await state.clear()
    await alog(m.from_user.id, f"Added force-join channel {chat.title}")
    await m.answer("✅ চ্যানেল যোগ হয়েছে। এখন থেকে ইউজারকে এতে জয়েন করতেই হবে।" + ("" if link else "\n⚠️ জয়েন লিংক পাওয়া যায়নি, Edit Link দিয়ে লিংক দিন।"))
    await fjcard(m, cur.lastrowid)


# ═════════════════════════ Error handler & main ═════════════════════════
@dp.error()
async def on_error(event: ErrorEvent):
    log.exception("Unhandled error: %s", event.exception)
    cq = event.update.callback_query
    if cq:
        with suppress(Exception):
            await cq.answer("⚠️ কিছু সমস্যা হয়েছে, আবার চেষ্টা করুন।", show_alert=True)
    elif event.update.message:
        with suppress(Exception):
            await event.update.message.answer("⚠️ কিছু সমস্যা হয়েছে, আবার চেষ্টা করুন।")
    return True


async def main():
    global DB
    if not TOKEN or not ADMINS:
        raise SystemExit("❌ bot.py এর উপরে TOKEN এবং ADMINS সেট করুন।")
    DB = await aiosqlite.connect(DB_PATH, isolation_level=None)
    DB.row_factory = aiosqlite.Row
    await DB.execute("PRAGMA journal_mode=WAL")
    await init_db()
    dp.include_router(ar)
    dp.include_router(ur)
    log.info("Bot started ✅")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await DB.close()


if __name__ == "__main__":
    asyncio.run(main())
