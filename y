#!/usr/bin/env python3
# UnitedRooBot Pro - Termux-ready
# Features: ketat/santai/bebas, addword/delword (massal owner-only), admin/owner panels,
# auto-backup, auto-restart on fatal error with backoff, anti-spam, anti-virtex, link filter.

import os
import sys
import time
import re
import json
import unicodedata
import traceback
from threading import Thread, Lock
from collections import defaultdict, deque
from datetime import datetime
import schedule
import logging

import telebot
from telebot import types
from flask import Flask

# -------------------------
# CONFIG (DIISI DARI USER)
# -------------------------
BOT_TOKEN = "7521260313:AAHFxT2tJ_NZiyvlUQuqyJbm4qqfzFmWMrc"   # <--- TOKEN BOT (dari user)
OWNER_ID = 6785784859                                       # <--- ID owner (dari user)
OWNER_IDS = [OWNER_ID]  # jika mau tambah owner, tambahkan di sini

DATA_DIR = "data"
DB_FILE = os.path.join(DATA_DIR, "db.json")
BADWORDS_FILE = os.path.join(DATA_DIR, "badwords.json")
WHITELIST_FILE = os.path.join(DATA_DIR, "whitelist.json")
LOG_SETTINGS_FILE = os.path.join(DATA_DIR, "logsettings.json")
LOG_FILE = os.path.join(DATA_DIR, "errors.log")

DEFAULT_MODE = "ketat"   # ketat / santai / bebas
SPAM_LIMIT = 10          # pesan per menit batas spam
MEDIA_LIMIT = 10
WINDOW_MEDIA = 30
FLOOD_JOIN_LIMIT = 10
FLOOD_JOIN_WINDOW = 30

MAX_MESSAGE_LENGTH = 4000
UNICODE_SYMBOL_REPEAT = 50

WARNING_MESSAGE = "⚠️ Pesan kamu telah dihapus karena melanggar aturan grup."

AUTO_BACKUP_HOURS = 12  # backup periodik setiap X jam
RESTART_BACKOFF_SECONDS = 10  # backoff jika restart beruntun

# -------------------------
# Logging & data folder
# -------------------------
if not os.path.exists(DATA_DIR):
    os.makedirs(DATA_DIR)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ],
)

# -------------------------
# JSON load/save helpers
# -------------------------
file_lock = Lock()

def load_json(path, default):
    if not os.path.exists(path):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(default, f, ensure_ascii=False, indent=2)
        except Exception:
            logging.exception("write default json error")
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        logging.exception("load_json error")
        return default

_default_badwords = {
    "santai": ["kontol","anjing","babi","bangsat","memek","pepek","tolol","idiot","bajingan","jancuk"],
    "ketat": ["kontol","memek","ngentot","pepek","jembut","bangsat","babi","anjing"]
}

db = load_json(DB_FILE, {"chats": {}})
badwords = load_json(BADWORDS_FILE, _default_badwords)
whitelist = load_json(WHITELIST_FILE, {"domains": [], "links": []})
logsettings = load_json(LOG_SETTINGS_FILE, {"default": {"enabled": True}})

def save_all():
    with file_lock:
        try:
            with open(DB_FILE, "w", encoding="utf-8") as f:
                json.dump(db, f, ensure_ascii=False, indent=2)
            with open(BADWORDS_FILE, "w", encoding="utf-8") as f:
                json.dump(badwords, f, ensure_ascii=False, indent=2)
            with open(WHITELIST_FILE, "w", encoding="utf-8") as f:
                json.dump(whitelist, f, ensure_ascii=False, indent=2)
            with open(LOG_SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(logsettings, f, ensure_ascii=False, indent=2)
        except Exception:
            logging.exception("save_all error")

def reload_configs():
    global db, badwords, whitelist, logsettings
    db = load_json(DB_FILE, db)
    badwords = load_json(BADWORDS_FILE, badwords)
    whitelist = load_json(WHITELIST_FILE, whitelist)
    logsettings = load_json(LOG_SETTINGS_FILE, logsettings)
    logging.info("Configs reloaded")

# -------------------------
# Bot init
# -------------------------
bot = telebot.TeleBot(BOT_TOKEN, parse_mode=None)
app = Flask(__name__)

# runtime trackers
message_times = defaultdict(lambda: defaultdict(deque))
media_times = defaultdict(lambda: defaultdict(deque))
join_times = defaultdict(deque)
warns = defaultdict(lambda: defaultdict(int))
last_restart_time = None

# -------------------------
# Normalisasi & deteksi
# -------------------------
def normalize_text(s):
    if not s:
        return ""
    s = unicodedata.normalize('NFKD', s)
    s = s.lower()
    subs = {
        '0':'o','1':'i','2':'z','3':'e','4':'a','5':'s','6':'g','7':'t','8':'b','9':'g',
        '@':'a','$':'s','!':'i','|':'i'
    }
    for k,v in subs.items():
        s = s.replace(k, v)
    s = re.sub(r'[\s\.\-_\*\|~`\'"<>‧·,;:()\[\]{}\\/]+','', s)
    s = re.sub(r'[^a-z0-9]', '', s)
    return s

def contains_badword(chat_id, text, mode=None):
    if not text:
        return False, None
    cfg = db.get("chats", {}).get(str(chat_id), {})
    if mode is None:
        mode = cfg.get("mode", DEFAULT_MODE)
    norm = normalize_text(text)
    list_santai = [normalize_text(w) for w in badwords.get("santai", [])]
    list_ketat = [normalize_text(w) for w in badwords.get("ketat", [])]
    if mode == "ketat":
        for w in list_ketat + list_santai:
            if w and w in norm:
                return True, w
    elif mode == "santai":
        for w in list_santai:
            if w and w in norm:
                return True, w
    else:  # bebas
        nsfw = ['porno','porn','bokep','sex','hentai','nude','sange']
        for k in nsfw:
            if k in norm:
                return True, k
        return False, None
    return False, None

import json

# Load whitelist user ID dari file JSON
try:
    with open("whitelist.json", "r") as f:
        whitelist = json.load(f)
except:
    whitelist = {"users": []}

def save_whitelist():
    with open("whitelist.json", "w") as f:
        json.dump(whitelist, f, indent=2)


def check_virtex(text):
    if not text:
        return False, None
    if len(text) > MAX_MESSAGE_LENGTH:
        return True, "length"
    try:
        runs = max((len(m.group(0)) for m in re.finditer(r'([^A-Za-z0-9\s])\1*', text)), default=0)
    except Exception:
        runs = 0
    if runs > UNICODE_SYMBOL_REPEAT:
        return True, "symbols"
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    if non_ascii > 1000:
        return True, "unicode-heavy"
    return False, None

def take_action_delete_only(chat_id, user_id, reason=None):
    # ✅ Kalau user ada di whitelist.json, abaikan (jangan dihapus)
    if str(user_id) in whitelist.get("users", []):
        return

    try:
        warns[chat_id][user_id] += 1
        bot.send_message(chat_id, WARNING_MESSAGE)
    except Exception:
        logging.exception("take_action_delete_only error")

# -------------------------
# Chat config helper
# -------------------------
def get_chat_cfg(chat_id):
    s = str(chat_id)
    if s not in db.get("chats", {}):
        db.setdefault("chats", {})[s] = {
            "mode": DEFAULT_MODE,
            "log_enabled": True,
            "whitelist": [],
            "badwords": [],
            "welcome": {"enabled": False, "text": "Selamat datang {user}!"}
        }
        save_all()
    return db["chats"][s]

# -------------------------
# Utilities: admin check & decorator
# -------------------------
def is_admin(chat_id, user_id):
    try:
        m = bot.get_chat_member(chat_id, user_id)
        return m.status in ("creator", "administrator")
    except Exception:
        return False

def only_admin(func):
    def wrapper(message):
        if message.from_user.id in OWNER_IDS:
            return func(message)
        if not is_admin(message.chat.id, message.from_user.id):
            bot.reply_to(message, "❌ Hanya admin yang dapat menggunakan perintah ini.")
            return
        return func(message)
    wrapper.__name__ = func.__name__
    return wrapper

def only_owner(func):
    def wrapper(message):
        if message.from_user.id not in OWNER_IDS:
            bot.reply_to(message, "⛔ Hanya pemilik bot yang dapat menggunakan perintah ini.")
            return
        return func(message)
    wrapper.__name__ = func.__name__
    return wrapper

# -------------------------
# Small helpers
# -------------------------
def short(text, n=120):
    if not text:
        return ""
    return (text[:n] + "...") if len(text) > n else text

# -------------------------
# Command handlers
# -------------------------
@bot.message_handler(commands=['start'])
def cmd_start(message):
    cfg = get_chat_cfg(message.chat.id)
    bot.reply_to(message, f"🚀 UnitedRooBot Pro — Mode: {cfg.get('mode', DEFAULT_MODE).upper()}\nGunakan /help untuk daftar perintah.")

@bot.message_handler(commands=['help'])
def cmd_help(message):
    help_text = (
        "Perintah admin (khusus admin):\n"
        "/setmode ketat|santai|bebas\n"
        "/whitelist add/remove domain|link\n|user_id"
        "/addword santai|ketat kata1, kata2, ...\n"
        "/delword santai|ketat kata  (owner only: /delword santai|ketat all)\n"
        "/reportbad (reply) atau /reportbad kata\n"
        "/listbad santai|ketat|all\n"
        "/setwelcome on/off pesan\n"
        "/setlog on/off\n"
        "/backup\n"
        "/restore\n\n"
        "Perintah owner:\n"
        "/refreshbot - restart bot\n"
        "/shutdown - matikan bot\n"
        "/ownerpanel - panel owner (inline)\n"
        "/adminpanel - panel admin (inline)\n"
        "/info - status bot di chat\n"
    )
    bot.reply_to(message, help_text)

@bot.message_handler(commands=['setmode'])
@only_admin
def cmd_setmode(message):
    try:
        args = message.text.split()
        if len(args) < 2:
            bot.reply_to(message, "Gunakan: /setmode ketat|santai|bebas")
            return
        mode = args[1].lower()
        if mode not in ("ketat","santai","bebas"):
            bot.reply_to(message, "Mode tidak valid.")
            return
        cfg = get_chat_cfg(message.chat.id)
        cfg["mode"] = mode
        save_all()
        bot.reply_to(message, f"✅ Mode diubah menjadi {mode}")
    except Exception:
        bot.reply_to(message, "Error setmode."); logging.exception("setmode error")

@bot.message_handler(commands=['whitelist'])
@only_admin
def cmd_whitelist(message):
    try:
        parts = message.text.split(maxsplit=2)
        if len(parts) < 3:
            bot.reply_to(message, "Gunakan: /whitelist add/remove domain|link")
            return
        action = parts[1].lower(); item = parts[2].strip()
        if action == "add":
            whitelist.setdefault("domains", []).append(item)
            save_all()
            bot.reply_to(message, f"✅ Ditambahkan ke whitelist: {item}")
        elif action == "remove":
            if item in whitelist.get("domains", []):
                whitelist["domains"].remove(item); save_all()
                bot.reply_to(message, f"✅ Dihapus dari whitelist: {item}")
            else:
                bot.reply_to(message, "Item tidak ditemukan di whitelist.")
        else:
            bot.reply_to(message, "Action invalid.")
    except Exception:
        bot.reply_to(message, "Error whitelist."); logging.exception("whitelist error")

@bot.message_handler(commands=['addword'])
@only_admin
def cmd_addword(message):
    try:
        parts = message.text.split(maxsplit=2)
        if len(parts) < 3:
            bot.reply_to(message, "Gunakan: /addword santai|ketat kata1, kata2, ...")
            return
        bucket = parts[1].lower()
        word_part = parts[2].strip()
        if bucket not in ("santai", "ketat"):
            bot.reply_to(message, "Bucket invalid.")
            return
        if word_part.startswith("[") and word_part.endswith("]"):
            word_part = word_part[1:-1]
        words = [w.strip() for w in re.split(r',|\n', word_part) if w.strip()]
        if not words:
            bot.reply_to(message, "Tidak ada kata yang valid.")
            return
        added = []
        for w in words:
            if w not in badwords.setdefault(bucket, []):
                badwords[bucket].append(w)
                added.append(w)
        save_all()
        bot.reply_to(message, f"✅ Ditambahkan ke {bucket}: {', '.join(added)}")
    except Exception:
        bot.reply_to(message, "Error addword."); logging.exception("addword error")

@bot.message_handler(commands=['delword'])
def cmd_delword(message):
    try:
        parts = message.text.split(maxsplit=2)
        if len(parts) < 3:
            bot.reply_to(message, "Gunakan: /delword santai|ketat kata (atau owner: /delword santai|ketat all)")
            return
        mode = parts[1].lower()
        target = parts[2].strip().lower()
        if mode not in ("santai","ketat"):
            bot.reply_to(message, "Mode tidak dikenal.")
            return
        if target == "all":
            if message.from_user.id not in OWNER_IDS:
                bot.reply_to(message, "🚫 Hanya pemilik bot yang bisa hapus semua kata secara massal.")
                return
            badwords.setdefault(mode, []).clear()
            save_all()
            bot.reply_to(message, f"✅ Semua kata dalam mode {mode} telah dihapus oleh pemilik bot.")
            return
        if (message.from_user.id not in OWNER_IDS) and (not is_admin(message.chat.id, message.from_user.id)):
            bot.reply_to(message, "❌ Hanya admin yang dapat menghapus kata satuan.")
            return
        lst = badwords.get(mode, [])
        if target in lst:
            lst.remove(target)
            save_all()
            bot.reply_to(message, f"✅ Kata '{target}' telah dihapus dari mode {mode}.")
        else:
            bot.reply_to(message, "Kata tidak ditemukan.")
    except Exception:
        bot.reply_to(message, "Error delword."); logging.exception("delword error")

@bot.message_handler(commands=['reportbad'])
@only_admin
def cmd_reportbad(message):
    try:
        if message.reply_to_message:
            bad_text = message.reply_to_message.text or getattr(message.reply_to_message, "caption", "") or ""
            token = " ".join(bad_text.strip().split()[:6])
            badwords.setdefault("ketat", []).append(token)
            save_all()
            bot.reply_to(message, f"✅ Pola dilaporkan dan ditambahkan ke ketat: {short(token,120)}")
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            bot.reply_to(message, "Balas pesan atau gunakan: /reportbad kata")
            return
        token = parts[1].strip()
        badwords.setdefault("ketat", []).append(token)
        save_all()
        bot.reply_to(message, f"✅ Pola dilaporkan dan ditambahkan ke ketat: {short(token,120)}")
    except Exception:
        bot.reply_to(message, "Error reportbad."); logging.exception("reportbad error")

@bot.message_handler(commands=['listbad'])
@only_admin
def cmd_listbad(message):
    try:
        parts = message.text.split()
        bucket = parts[1] if len(parts) > 1 else "all"
        if bucket in ("santai","all"):
            s = "\n".join(badwords.get("santai", [])) or "(kosong)"
            bot.reply_to(message, f"-- SANTAI --\n{ s[:4000] }")
        if bucket in ("ketat","all"):
            k = "\n".join(badwords.get("ketat", [])) or "(kosong)"
            bot.reply_to(message, f"-- KETAT --\n{ k[:4000] }")
    except Exception:
        bot.reply_to(message, "Error listbad."); logging.exception("listbad error")

@bot.message_handler(commands=['setwelcome'])
@only_admin
def cmd_setwelcome(message):
    try:
        parts = message.text.split(maxsplit=2)
        cfg = get_chat_cfg(message.chat.id)
        if len(parts) < 2:
            bot.reply_to(message, "Gunakan /setwelcome on/off [pesan]")
            return
        if parts[1] == "off":
            cfg["welcome"] = {"enabled": False, "text": ""}; save_all(); bot.reply_to(message, "✅ Welcome disabled"); return
        if parts[1] == "on":
            text = parts[2] if len(parts) > 2 else "Selamat datang {user}!"
            cfg["welcome"] = {"enabled": True, "text": text}; save_all(); bot.reply_to(message, "✅ Welcome diset"); return
    except Exception:
        bot.reply_to(message, "Error setwelcome."); logging.exception("setwelcome error")

@bot.message_handler(commands=['setlog'])
@only_admin
def cmd_setlog(message):
    try:
        parts = message.text.split()
        if len(parts) < 2:
            bot.reply_to(message, "Gunakan /setlog on/off"); return
        val = parts[1].lower()
        cfg = get_chat_cfg(message.chat.id)
        cfg["log_enabled"] = (val == "on"); save_all()
        bot.reply_to(message, f"Log diatur: {val}")
    except Exception:
        bot.reply_to(message, "Error setlog."); logging.exception("setlog error")

@bot.message_handler(commands=['backup'])
@only_admin
def cmd_backup(message):
    try:
        save_all(); bot.reply_to(message, "✅ Backup selesai.")
    except Exception:
        bot.reply_to(message, "Error backup."); logging.exception("backup error")

@bot.message_handler(commands=['restore'])
@only_admin
def cmd_restore(message):
    try:
        global db, badwords, whitelist, logsettings
        db = load_json(DB_FILE, db)
        badwords = load_json(BADWORDS_FILE, badwords)
        whitelist = load_json(WHITELIST_FILE, whitelist)
        logsettings = load_json(LOG_SETTINGS_FILE, logsettings)
        bot.reply_to(message, "✅ Restore selesai.")
    except Exception:
        bot.reply_to(message, "Error restore."); logging.exception("restore error")

@bot.message_handler(commands=['refreshbot'])
@only_owner
def cmd_refreshbot(message):
    try:
        bot.reply_to(message, "🔄 Memulai ulang bot sekarang...")
        python = sys.executable
        os.execv(python, [python] + sys.argv)
    except Exception:
        bot.reply_to(message, "Error refresh."); logging.exception("refreshbot error")

@bot.message_handler(commands=['shutdown'])
@only_owner
def cmd_shutdown(message):
    try:
        bot.reply_to(message, "🛑 Bot dimatikan oleh pemilik.")
        sys.exit(0)
    except Exception:
        logging.exception("shutdown error"); sys.exit(1)

@bot.message_handler(commands=['info'])
def cmd_info(message):
    try:
        cfg = get_chat_cfg(message.chat.id)
        mode = cfg.get("mode", DEFAULT_MODE)
        members = "-"
        try:
            members = bot.get_chat_members_count(message.chat.id)
        except: pass
        text = (
            f"📋 Info Grup:\n"
            f"Mode: {mode}\n"
            f"Members: {members}\n"
            f"Owner: {OWNER_ID}\n"
            f"Auto-backup: every {AUTO_BACKUP_HOURS} hours\n"
        )
        bot.reply_to(message, text)
    except Exception:
        bot.reply_to(message, "Error info."); logging.exception("info error")

@bot.message_handler(commands=['stats'])
@only_owner
def cmd_stats(message):
    try:
        chats = len(db.get("chats", {}))
        bw_ketat = len(badwords.get("ketat", []))
        bw_santai = len(badwords.get("santai", []))
        text = f"📊 Bot Stats:\nChats configured: {chats}\nBadwords ketat: {bw_ketat}\nBadwords santai: {bw_santai}\nTime: {datetime.utcnow()}"
        bot.reply_to(message, text)
    except Exception:
        bot.reply_to(message, "Error stats."); logging.exception("stats error")

# -------------------------
# Inline panels
# -------------------------
def make_owner_panel():
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("📊 Info", callback_data="owner_info"),
           types.InlineKeyboardButton("♻️ Refresh", callback_data="owner_refresh"))
    kb.row(types.InlineKeyboardButton("📁 Backup", callback_data="owner_backup"),
           types.InlineKeyboardButton("🔒 Shutdown", callback_data="owner_shutdown"))
    kb.row(types.InlineKeyboardButton("🔄 Reload Config", callback_data="owner_reload"))
    return kb

def make_admin_panel():
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("📋 List Bad", callback_data="admin_listbad"),
           types.InlineKeyboardButton("➕ Addword", callback_data="admin_addword"))
    kb.row(types.InlineKeyboardButton("⚙️ Mode Info", callback_data="admin_modeinfo"),
           types.InlineKeyboardButton("🔁 Refresh (owner)", callback_data="owner_refresh"))
    return kb

@bot.message_handler(commands=['ownerpanel'])
@only_owner
def cmd_ownerpanel(message):
    bot.reply_to(message, "Owner Panel:", reply_markup=make_owner_panel())

@bot.message_handler(commands=['adminpanel'])
@only_admin
def cmd_adminpanel(message):
    bot.reply_to(message, "Admin Panel:", reply_markup=make_admin_panel())

@bot.callback_query_handler(func=lambda call: True)
def callback_query_handler(call):
    try:
        data = call.data
        uid = call.from_user.id
        if data == "owner_info":
            if uid not in OWNER_IDS:
                bot.answer_callback_query(call.id, "Owner only")
                return
            bot.edit_message_text("Owner: retrieving stats...", call.message.chat.id, call.message.message_id)
            bot.send_message(uid, "🔎 Owner info requested.")
            bot.answer_callback_query(call.id, "Sent to owner")
        elif data == "owner_refresh":
            if uid not in OWNER_IDS:
                bot.answer_callback_query(call.id, "Owner only")
                return
            bot.answer_callback_query(call.id, "Restarting...")
            bot.send_message(uid, "🔄 Owner requested restart. Restarting now.")
            python = sys.executable
            os.execv(python, [python] + sys.argv)
        elif data == "owner_backup":
            if uid not in OWNER_IDS:
                bot.answer_callback_query(call.id, "Owner only")
                return
            save_all()
            bot.answer_callback_query(call.id, "Backup done")
            bot.send_message(uid, "✅ Backup complete.")
        elif data == "owner_shutdown":
            if uid not in OWNER_IDS:
                bot.answer_callback_query(call.id, "Owner only")
                return
            bot.answer_callback_query(call.id, "Shutdown")
            bot.send_message(uid, "🛑 Shutting down...")
            sys.exit(0)
        elif data == "owner_reload":
            if uid not in OWNER_IDS:
                bot.answer_callback_query(call.id, "Owner only")
                return
            reload_configs()
            bot.answer_callback_query(call.id, "Config reloaded")
            bot.send_message(uid, "✅ Config reloaded.")
        elif data == "admin_listbad":
            if not is_admin(call.message.chat.id, uid):
                bot.answer_callback_query(call.id, "Admin only")
                return
            kb_text = "-- SANTAI --\n" + ("\n".join(badwords.get("santai", []))[:1500]) + "\n\n-- KETAT --\n" + ("\n".join(badwords.get("ketat", []))[:1500])
            bot.edit_message_text(kb_text, call.message.chat.id, call.message.message_id)
            bot.answer_callback_query(call.id, "Listed")
        else:
            bot.answer_callback_query(call.id, "Unknown")
    except Exception:
        logging.exception("callback_query_handler error")
        try:
            bot.answer_callback_query(call.id, "Error")
        except:
            pass

# -------------------------
# Core handler (anti spam, badword, virtex, link)
# -------------------------
@bot.message_handler(func=lambda m: True, content_types=['text','sticker','photo','video','document','animation','video_note'])
def handle_all(message):
    try:
        chat_id = message.chat.id
        user_id = message.from_user.id
        cfg = get_chat_cfg(chat_id)
        mode = cfg.get("mode", DEFAULT_MODE)

        if message.from_user.is_bot:
            return

        text_raw = message.text or getattr(message, "caption", "") or ""
        if not text_raw:
            return

        text_clean = normalize_text(text_raw)

        kata_18 = ["bokep", "nude", "seks", "porno", "jav", "ml", "18", "hentai"]
        kata_judi = ["slot", "casino", "judi", "bet", "togel", "parlay", "maxwin", "bandar"]

        if any(k in text_clean for k in kata_18):
            try:
                bot.delete_message(chat_id, message.message_id)
                bot.reply_to(message, "🚫 Pesan telah dihapus karena mengandung konten 18+.")
            except: pass
            return

        if any(k in text_clean for k in kata_judi):
            try:
                bot.delete_message(chat_id, message.message_id)
                bot.reply_to(message, "🚫 Pesan telah dihapus karena melakukan promosi judi.")
            except: pass
            return

        now = time.time()
        dq = message_times[chat_id][user_id]
        dq.append(now)
        while dq and now - dq[0] > 60:
            dq.popleft()
        if len(dq) > SPAM_LIMIT:
            try: bot.delete_message(chat_id, message.message_id)
            except: pass
            take_action_delete_only(chat_id, user_id, reason="spam")
            return

        if message.content_type in ('photo','video','document','animation','video_note','sticker'):
            mdq = media_times[chat_id][user_id]
            mdq.append(now)
            while mdq and now - mdq[0] > WINDOW_MEDIA:
                mdq.popleft()
            if len(mdq) > MEDIA_LIMIT:
                try: bot.delete_message(chat_id, message.message_id)
                except: pass
                take_action_delete_only(chat_id, user_id, reason="media-flood")
                return

        is_vir, vr = check_virtex(text_raw)
        if is_vir:
            try: bot.delete_message(chat_id, message.message_id)
            except: pass
            take_action_delete_only(chat_id, user_id, reason=f"virtex:{vr}")
            return

        bad, matched = contains_badword(chat_id, text_raw, mode=mode)
        if bad:
            if mode == "bebas":
                nsfw_keys = ['porno','porn','bokep','sex','hentai','nude','sange']
                if any(k in normalize_text(text_raw) for k in nsfw_keys):
                    try: bot.delete_message(chat_id, message.message_id)
                    except: pass
                    take_action_delete_only(chat_id, user_id, reason=f"nsfw:{matched}")
                    return
                else:
                    return
            try:
                bot.delete_message(chat_id, message.message_id)
            except: pass
            take_action_delete_only(chat_id, user_id, reason=f"badword:{matched}")
            return

        found = link_regex.findall(text_raw)
        if found:
            for link in found:
                if is_whitelisted_link(link):
                    continue
                low = link.lower()
                blocked_keywords = ["18","sex","porno","bokep","nude","casino","slot","bet","dewasa","nsfw","hentai","sange","porn"]
                if any(k in low for k in blocked_keywords) or ("t.me/" in low and "joinchat" in low):
                    try: bot.delete_message(chat_id, message.message_id)
                    except: pass
                    take_action_delete_only(chat_id, user_id, reason=f"link-nsfw:{link}")
                    return
                else:
                    if mode == "ketat":
                        try: bot.delete_message(chat_id, message.message_id)
                        except: pass
                        take_action_delete_only(chat_id, user_id, reason=f"link:{link}")
                        return
                    else:
                        pass

    except Exception:
        logging.exception("handle_all error")
        try:
            bot.send_message(OWNER_ID, "[ERROR] handle_all exception, restarting")
        except:
            pass
        safe_restart()

# -------------------------
# Join handler
# -------------------------
@bot.message_handler(content_types=['new_chat_members'])
def on_user_join(message):
    try:
        chat_id = message.chat.id
        now = time.time()
        qt = join_times[chat_id]
        qt.append(now)
        while qt and now - qt[0] > FLOOD_JOIN_WINDOW:
            qt.popleft()
        if len(qt) > FLOOD_JOIN_LIMIT:
            try: bot.send_message(chat_id, "🚨 Mode lockdown: flood join terdeteksi. Mohon tunggu, admin memeriksa.")
            except: pass
        cfg = get_chat_cfg(chat_id)
        welcome = cfg.get("welcome", {})
        if welcome.get("enabled", False):
            for u in message.new_chat_members:
                try:
                    txt = welcome.get("text", "Selamat datang {user}!")
                    txt = txt.replace("{user}", u.first_name or "")
                    txt = txt.replace("{group}", message.chat.title or "")
                    bot.send_message(chat_id, txt)
                except: pass
    except Exception:
        logging.exception("on_user_join error")

# -------------------------
# Flask health & scheduler
# -------------------------
@app.route('/')
def home():
    return "UnitedRooBot Pro running."

def periodic_backup():
    try:
        save_all()
        logging.info("[%s] Auto backup done", datetime.utcnow())
    except Exception:
        logging.exception("periodic_backup error")

def run_schedule_loop():
    schedule.every(AUTO_BACKUP_HOURS).hours.do(periodic_backup)
    while True:
        try:
            schedule.run_pending()
            time.sleep(1)
        except Exception:
            logging.exception("scheduler loop error")
            time.sleep(5)

# -------------------------
# Restart helpers
# -------------------------
def safe_restart():
    global last_restart_time
    now = time.time()
    if last_restart_time and (now - last_restart_time) < RESTART_BACKOFF_SECONDS:
        logging.warning("Restart attempted too soon; sleeping %s seconds", RESTART_BACKOFF_SECONDS)
        time.sleep(RESTART_BACKOFF_SECONDS)
    last_restart_time = time.time()
    try:
        python = sys.executable
        os.execv(python, [python] + sys.argv)
    except Exception:
        logging.exception("safe_restart failed")
        try:
            sys.exit(1)
        except:
            os._exit(1)

# -------------------------
# Run helpers
# -------------------------
def run_flask_server():
    try:
        app.run(host="0.0.0.0", port=8080)
    except Exception:
        logging.exception("Flask server error")

def run_bot_polling():
    logging.info("Starting bot polling...")
    bot.infinity_polling(timeout=60, long_polling_timeout=60)

# -------------------------
# Main
# -------------------------
if __name__ == "__main__":
    Thread(target=run_flask_server, daemon=True).start()
    Thread(target=run_schedule_loop, daemon=True).start()
    save_all()
    try:
        run_bot_polling()
    except Exception:
        logging.exception("Fatal polling error")
        try:
            bot.send_message(OWNER_ID, f"[FATAL] Bot error on start. Restarting...")
        except:
            pass
        safe_restart()
