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
import re
import subprocess
import threading
import telebot
from telebot import types
from flask import Flask
import json, os, time
from telebot import TeleBot, types
from collections import deque
qt = deque()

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
whitelist = load_json(WHITELIST_FILE, {"user_id": []})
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
    # Cek apakah user termasuk whitelist
    if str(user_id) in [str(u) for u in whitelist.get("users", [])]:
        return  # Langsung keluar, jangan hapus pesan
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


def delete_message_later(chat_id, message_id, delay=10):
    """Hapus pesan setelah delay detik"""
    def job():
        time.sleep(delay)
        try:
            bot.delete_message(chat_id, message_id)
        except:
            pass  # kalau gagal hapus, biarin aja
    threading.Thread(target=job).start()

# -------------------------
# Command handlers
# -------------------------
@bot.message_handler(commands=['start'])
def cmd_start(message):
    cfg = get_chat_cfg(message.chat.id)
    bot.reply_to(
        message,
        f"🚀 UnitedRooBot Pro — Mode: {cfg.get('mode', DEFAULT_MODE).upper()}\nGunakan /help untuk daftar perintah."
    )

# -------------------------
# /help → Panel Bantuan
# -------------------------
@bot.message_handler(commands=['help'])
def cmd_help(message):
    user_id = message.from_user.id
    if user_id not in OWNER_IDS:
        return bot.reply_to(message, "⚠️ Fitur ini hanya untuk owner/admin.")

    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_admin = types.InlineKeyboardButton("🛡️ Admin Commands", callback_data="help_admin")
    btn_owner = types.InlineKeyboardButton("👑 Owner Commands", callback_data="help_owner")
    btn_info = types.InlineKeyboardButton("ℹ️ Info Bot", callback_data="help_info")
    markup.add(btn_admin, btn_owner, btn_info)

    bot.send_message(
        message.chat.id,
        "🧭 <b>UnitedRooBot Pro — Panel Bantuan</b>\nPilih kategori di bawah ini:",
        parse_mode="HTML",
        reply_markup=markup
    )


# -------------------------
# Callback untuk tombol
# -------------------------
@bot.callback_query_handler(func=lambda call: call.data.startswith("help_"))
def callback_help(call):
    data = call.data

    if data == "help_admin":
        text = (
            "<b>🛡️ Perintah Admin</b>\n\n"
            "/setmode ketat|santai|bebas — Atur mode filter\n"
            "/whitelist add|remove user_id — Tambah/hapus user whitelist\n"
            "/addword santai|ketat kata1, kata2, ... — Tambah kata kasar\n"
            "/delword santai|ketat kata1, kata2, ... — Hapus kata kasar\n"
            "/reportbad (reply/kata) — Laporkan kata kasar\n"
            "/listbad santai|ketat|all — Lihat daftar kata kasar\n"
            "/setwelcome on/off pesan — Atur pesan selamat datang\n"
            "/setlog on/off — Aktif/nonaktifkan log\n"
            "/backup — Backup database bot\n"
            "/restore — Restore database bot\n"
            "/info_user — Info pengguna\n"
            "/warn @user [alasan] — Beri peringatan\n"
            "/unwarn @user — Hapus peringatan\n"
            "/warnlist — Lihat daftar user yang diwarn\n"
            "/mute @user [menit] — Diamkan user\n"
            "/unmute @user — Lepas mute\n"
            "/ban @user [alasan] — Ban user\n"
            "/unban @user — Lepas ban\n"
            "/clearchat [jumlah] — Hapus pesan\n"
            "/lock [fitur] — Kunci fitur tertentu\n"
            "/unlock [fitur] — Buka fitur tertentu\n"
            "/whois @user — Info member\n"
            "/modlog — Log moderator\n"
            "/activity — Statistik aktivitas\n"
            "/rules — Tampilkan aturan grup\n"
            "/tagall [pesan opsional] — Tag semua member"
        )
    elif data == "help_owner":
        text = (
            "<b>👑 Perintah Owner</b>\n\n"
            "/refreshbot — Restart bot\n"
            "/shutdown — Matikan bot\n"
            "/broadcast [pesan] — Kirim pesan ke semua grup\n"
            "/groupstats — Statistik grup\n"
            "/updatebot — Update bot ke versi terbaru\n"
            "/ownerpanel — Panel owner\n"
            "/adminpanel — Panel admin\n"
            "/info_bot — Info bot\n"
            "/purge — Hapus pesan tertentu"
        )
    elif data == "help_info":
        text = (
            "<b>ℹ️ Info Tambahan</b>\n\n"
            "Bot ini dilengkapi sistem moderasi otomatis, logging, panel owner, "
            "dan fitur keamanan untuk menjaga grup tetap bersih dari spam, judi, dan kata kasar."
        )
    else:
        text = "❌ Menu tidak ditemukan."

    # Tambahkan tombol balik
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("⬅️ Kembali", callback_data="back_main"))

    bot.edit_message_text(
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        text=text,
        parse_mode="HTML",
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == "back_main")
def callback_back(call):
    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_admin = types.InlineKeyboardButton("🛡️ Admin Commands", callback_data="help_admin")
    btn_owner = types.InlineKeyboardButton("👑 Owner Commands", callback_data="help_owner")
    btn_info = types.InlineKeyboardButton("ℹ️ Info Bot", callback_data="help_info")
    markup.add(btn_admin, btn_owner, btn_info)

    bot.edit_message_text(
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        text="🧭 <b>UnitedRooBot Pro — Panel Bantuan</b>\nPilih kategori di bawah ini:",
        parse_mode="HTML",
        reply_markup=markup
    )

@bot.message_handler(commands=['info_user'])
def info_user(message):
    # Kalau user membalas pesan orang lain
    if message.reply_to_message:
        target = message.reply_to_message.from_user
        info_text = (
            f"👤 *Info Pengguna (Reply):*\n"
            f"🆔 ID: `{target.id}`\n"
            f"👽 Username: @{target.username if target.username else '—'}\n"
            f"📛 Nama: {target.first_name} {target.last_name or ''}\n"
            f"🌐 Bahasa: {target.language_code if target.language_code else '—'}\n"
        )
    else:
        # Kalau gak reply siapa pun, tampilkan info pengirim
        user = message.from_user
        info_text = (
            f"👤 *Info Pengguna:*\n"
            f"🆔 ID: `{user.id}`\n"
            f"👽 Username: @{user.username if user.username else '—'}\n"
            f"📛 Nama: {user.first_name} {user.last_name or ''}\n"
            f"🌐 Bahasa: {user.language_code if user.language_code else '—'}\n"
        )

    bot.reply_to(message, info_text, parse_mode='Markdown')

DATA_FILE = "moderation.json"

# ====================
#  Fungsi Load/Save
# ====================
def load_data():
    if not os.path.exists(DATA_FILE):
        return {"warns": {}, "mutes": {}, "bans": {}}
    with open(DATA_FILE, "r") as f:
        return json.load(f)

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

# ====================
#  Fungsi bantu ambil user
# ====================
def get_target_user(message):
    """Return user object dan user_id berdasarkan reply atau @username"""
    # pakai reply dulu
    if message.reply_to_message:
        return message.reply_to_message.from_user, message.reply_to_message.from_user.id
    # pakai @username
    args = message.text.split()
    if len(args) < 2:
        return None, None
    username = args[1].replace("@", "")
    try:
        member = bot.get_chat_member(message.chat.id, username)
        return member.user, member.user.id
    except:
        return None, None

# ====================
#  /warn
# ====================
@bot.message_handler(commands=['warn'])
def cmd_warn(message):
    user, user_id = get_target_user(message)
    if not user:
        return bot.reply_to(message, "⚠️ Reply pesan user atau tulis @username")
    alasan = " ".join(message.text.split()[2:]) if len(message.text.split())>2 else "Tanpa alasan"
    data = load_data()
    data["warns"][str(user_id)] = data["warns"].get(str(user_id),0)+1
    save_data(data)
    bot.reply_to(message, f"⚠️ {user.first_name} mendapat peringatan ke-{data['warns'][str(user_id)]}\nAlasan: {alasan}")

# ====================
#  /unwarn
# ====================
@bot.message_handler(commands=['unwarn'])
def cmd_unwarn(message):
    user, user_id = get_target_user(message)
    if not user:
        return bot.reply_to(message, "⚠️ Reply pesan user atau tulis @username")
    data = load_data()
    if str(user_id) in data["warns"]:
        data["warns"].pop(str(user_id))
        save_data(data)
        bot.reply_to(message, f"✅ Peringatan {user.first_name} dihapus.")
    else:
        bot.reply_to(message, "❌ User ini tidak punya peringatan.")

# ====================
#  /warnlist
# ====================
@bot.message_handler(commands=['warnlist'])
def cmd_warnlist(message):
    data = load_data()
    warns = data.get("warns",{})
    if not warns:
        return bot.reply_to(message,"📋 Tidak ada user yang mendapat peringatan.")
    teks = "📋 *Daftar Pelanggar:*\n"
    for uid,count in warns.items():
        try:
            member = bot.get_chat_member(message.chat.id,int(uid))
            name = member.user.first_name
        except:
            name = f"User ID {uid}"
        teks += f"- {name} : {count}x peringatan\n"
    bot.reply_to(message, teks, parse_mode="Markdown")

# ====================
#  /mute
# ====================
@bot.message_handler(commands=['mute'])
def cmd_mute(message):
    target_id = None

    # 1. Kalau reply
    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
    else:
        # 2. Kalau pakai @username
        args = message.text.split()
        if len(args) > 1 and args[1].startswith("@"):
            username = args[1][1:]
            try:
                # Cari member berdasarkan username
                members = bot.get_chat_administrators(message.chat.id) + bot.get_chat_members_count(message.chat.id)
                user = bot.get_chat_member(message.chat.id, username)
                target_id = user.user.id
            except:
                bot.reply_to(message, "⚠️ Username tidak ditemukan di grup ini.")
                return

    if target_id:
        try:
            bot.restrict_chat_member(
                chat_id=message.chat.id,
                user_id=target_id,
                can_send_messages=False
            )
            bot.reply_to(message, f"✅ User telah di-mute")
        except Exception as e:
            bot.reply_to(message, f"⚠️ Gagal mute: {e}")
    else:
        bot.reply_to(message, "⚠️ Reply pesan atau tulis @username")

# ====================
#  /unmute
# ====================
@bot.message_handler(commands=['unmute'])
def cmd_unmute(message):
    user,user_id = get_target_user(message)
    if not user:
        return bot.reply_to(message,"⚠️ Reply pesan user atau tulis @username")
    bot.restrict_chat_member(message.chat.id,user_id,permissions=types.ChatPermissions(can_send_messages=True))
    bot.reply_to(message,f"🔊 {user.first_name} sudah dilepas mute.")

# ====================
#  /ban
# ====================
@bot.message_handler(commands=['ban'])
def cmd_ban(message):
    user,user_id = get_target_user(message)
    if not user:
        return bot.reply_to(message,"⚠️ Reply pesan user atau tulis @username")
    bot.ban_chat_member(message.chat.id,user_id)
    bot.reply_to(message,f"🚫 {user.first_name} telah diban dari grup.")

# ====================
#  /unban
# ====================
@bot.message_handler(commands=['unban'])
def cmd_unban(message):
    args = message.text.split()
    if len(args)<2:
        return bot.reply_to(message,"⚠️ Gunakan: /unban @username atau reply pesan")
    username = args[1].replace("@","")
    try:
        member = bot.get_chat_member(message.chat.id,username)
        bot.unban_chat_member(message.chat.id,member.user.id)
        bot.reply_to(message,f"✅ {member.user.first_name} sudah diunban.")
    except:
        bot.reply_to(message,"❌ Gagal unban, pastikan username benar atau bot admin.")

# ====================
#  /clearchat
# ====================
@bot.message_handler(commands=['clearchat'])
def cmd_clearchat(message):
    try:
        jumlah = int(message.text.split()[1])
    except:
        jumlah = 200
    for i in range(jumlah):
        try:
            bot.delete_message(message.chat.id,message.message_id-i)
        except:
            pass
    bot.send_message(message.chat.id,f"🧹 {jumlah} pesan terakhir dihapus.")

# ====================
#  /lock
# ====================
@bot.message_handler(commands=['lock'])
def cmd_lock(message):
    fitur = " ".join(message.text.split()[1:]) or "semua fitur"
    bot.reply_to(message,f"🔒 {fitur} dikunci (dummy, bisa dikembangkan).")

# ====================
#  /unlock
# ====================
@bot.message_handler(commands=['unlock'])
def cmd_unlock(message):
    fitur = " ".join(message.text.split()[1:]) or "semua fitur"
    bot.reply_to(message,f"🔓 {fitur} dibuka kembali.")

# ====================
#  /whois
# ====================
@bot.message_handler(commands=['whois'])
def cmd_whois(message):
    user,user_id = get_target_user(message)
    if not user:
        return bot.reply_to(message,"⚠️ Reply pesan user atau tulis @username")
    teks = f"👤 Info User:\nNama: {user.first_name}\nUsername: @{user.username}\nID: {user.id}"
    bot.reply_to(message,teks)

# ====================
#  /modlog
# ====================
@bot.message_handler(commands=['modlog'])
def cmd_modlog(message):
    bot.reply_to(message,"🗂️ Log moderasi belum diaktifkan (bisa dikembangkan ke file).")

# ====================
#  /activity
# ====================
@bot.message_handler(commands=['activity'])
def cmd_activity(message):
    data = load_data()
    teks = f"📊 Statistik Moderasi:\n- Warn: {len(data.get('warns',{}))}\n- Mute: {len(data.get('mutes',{}))}\n- Ban: {len(data.get('bans',{}))}"
    bot.reply_to(message,teks)

# ====================
#  /rules
# ====================
@bot.message_handler(commands=['rules'])
def cmd_rules(message):
    teks = "📜 Aturan Grup:\n1. Jangan spam\n2. Hormati sesama member\n3. Dilarang link/iklan\n4. Gunakan bahasa sopan"
    bot.reply_to(message,teks)

# ====================
#  /tagall
# ====================
@bot.message_handler(commands=['tagall'])
def cmd_tagall(message):
    try:
        members = bot.get_chat_administrators(message.chat.id)
    except:
        members=[]
    teks = "📢 TagAll:\n"
    if members:
        teks += " ".join([f"@{m.user.username}" for m in members if m.user.username])
    else:
        teks += "_Tidak bisa memuat member_"
    bot.send_message(message.chat.id,teks,parse_mode="Markdown")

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
            bot.reply_to(message, "Gunakan:\n/whitelist add <user_id>\n/whitelist remove <user_id>")
            return

        action = parts[1].lower()
        user_id = parts[2].strip()

        if action == "add":
            if user_id not in [str(u) for u in whitelist.get("users", [])]:
                whitelist.setdefault("users", []).append(user_id)
                save_whitelist()
                bot.reply_to(message, f"✅ User ID `{user_id}` ditambahkan ke whitelist.")
            else:
                bot.reply_to(message, "⚠️ User sudah ada di whitelist.")

        elif action == "remove":
            if user_id in [str(u) for u in whitelist.get("users", [])]:
                whitelist["users"] = [u for u in whitelist["users"] if str(u) != user_id]
                save_whitelist()
                bot.reply_to(message, f"✅ User ID `{user_id}` dihapus dari whitelist.")
            else:
                bot.reply_to(message, "⚠️ User tidak ditemukan di whitelist.")

        else:
            bot.reply_to(message, "❌ Gunakan perintah: /whitelist add <id> atau /whitelist remove <id>")

    except Exception:
        bot.reply_to(message, "⚠️ Terjadi error saat mengubah whitelist.")
        logging.exception("whitelist error")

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

    # Ambil daftar chat/group yang bot kelola
    # Misal disimpan di file JSON / dictionary

@bot.message_handler(commands=['broadcast'])
def cmd_broadcast(message):
    user_id = message.from_user.id
    if user_id not in OWNER_IDS:
        return bot.reply_to(message, "⚠️ Fitur ini hanya untuk owner.")

    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        return bot.reply_to(message, "❗ Gunakan: /broadcast [pesan]")

    broadcast_text = args[1]

    # Ambil daftar chat/group yang bot kelola
    chats = load_data().get("groups", [])

    sent = 0
    failed = 0

    for chat_id in chats:
        try:
            bot.send_message(chat_id, broadcast_text)
            sent += 1
            time.sleep(0.05)  # biar nggak spam terlalu cepat
        except Exception as e:
            logging.exception(f"Gagal kirim ke {chat_id}: {e}")
            failed += 1

    bot.reply_to(message, f"✅ Broadcast selesai!\nTerkirim: {sent}\nGagal: {failed}")

# -------------------------
# /groupstats → Statistik Grup
# -------------------------
@bot.message_handler(commands=['groupstats'])
def groupstats(message):
    user_id = message.from_user.id
    chat_id = message.chat.id

    # Hanya admin/owner
    if user_id not in OWNER_IDS:
        return bot.reply_to(message, "⚠️ Hanya owner/admin yang bisa melihat statistik grup.")

    try:
        # Ambil info grup
        chat = bot.get_chat(chat_id)
        members = bot.get_chat_members_count(chat_id)
        title = chat.title or "Grup ini"

        # Contoh statistik sederhana
        text = (
            f"📊 <b>Statistik Grup</b>\n"
            f"Nama Grup: {title}\n"
            f"Jumlah Member: {members}\n"
            f"Chat ID: {chat_id}\n"
        )

        bot.send_message(chat_id, text, parse_mode="HTML")
    except Exception as e:
        bot.reply_to(message, f"❌ Gagal mengambil statistik grup.\n{e}")

# -------------------------
# /updatebot → Update Bot dari GitHub
# -------------------------
@bot.message_handler(commands=['updatebot'])
def cmd_updatebot(message):
    user_id = message.from_user.id
    chat_id = message.chat.id

    # Hanya owner yang bisa
    if user_id not in OWNER_IDS:
        return bot.reply_to(message, "⚠️ Fitur ini hanya untuk owner.")

    # Kirim pesan awal
    msg = bot.send_message(chat_id, "📥 Sedang menarik update dari GitHub...")

    # Thread update supaya bot tetap responsive
    def update_thread():
        try:
            # jalankan git pull
            output = subprocess.getoutput("git pull origin main")
            try:
                bot.edit_message_text(
                    chat_id, 
                    msg.message_id, 
                    f"📥 Hasil update:\n<pre>{output}</pre>", 
                    parse_mode="HTML"
                )
            except:
                bot.send_message(
                    chat_id, 
                    f"📥 Hasil update:\n<pre>{output}</pre>", 
                    parse_mode="HTML"
                )

            # Opsional: restart bot otomatis setelah update
            # Uncomment kalau mau bot restart sendiri
            # bot.send_message(chat_id, "♻️ Restart bot untuk menerapkan update...")
            # subprocess.getoutput("pkill -f 'python main.py'")
            
        except Exception as e:
            try:
                bot.edit_message_text(
                    chat_id, 
                    msg.message_id, 
                    f"❌ Update gagal:\n<pre>{e}</pre>", 
                    parse_mode="HTML"
                )
            except:
                bot.send_message(
                    chat_id, 
                    f"❌ Update gagal:\n<pre>{e}</pre>", 
                    parse_mode="HTML"
                )

    # Jalankan thread
    threading.Thread(target=update_thread).start()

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

# ==========================
# 🔗 REGEX DETEKSI LINK
# ==========================
link_regex = re.compile(
    r"(?:https?://|www\.|t\.me/|telegram\.me/)[^\s]+",
    re.IGNORECASE  # <-- ini buat biar regex nggak case-sensitive
)

# Contoh penggunaan
teks = "Cek link ini: https://t.me/example dan http://www.test.com"
hasil = link_regex.findall(teks)
print(hasil)

# ==========================
# 🧹 Command /purge
# ==========================
@bot.message_handler(commands=["purge"])
def purge_messages(message):
    try:
        chat_id = message.chat.id
        user_id = message.from_user.id

        # ✅ Cek apakah user admin
        try:
            member = bot.get_chat_member(chat_id, user_id)
            if member.status not in ["administrator", "creator"]:
                bot.reply_to(message, "⚠️ Fitur ini hanya untuk admin, bro!")
                return
        except Exception:
            bot.reply_to(message, "⚠️ Gagal memverifikasi status admin.")
            return

        # ✅ Wajib reply pesan pertama yang mau dihapus
        if not message.reply_to_message:
            bot.reply_to(message, "❗ Balas pesan pertama yang mau kamu hapus dengan /purge")
            return

        start_id = message.reply_to_message.message_id
        end_id = message.message_id

        # ✅ Hapus pesan satu per satu dengan jeda aman
        count = 0
        for msg_id in range(start_id, end_id + 1):
            try:
                bot.delete_message(chat_id, msg_id)
                count += 1
                time.sleep(0.05)  # jeda aman biar gak di-rate limit Telegram
            except Exception:
                pass

        # ✅ Kasih laporan hasil
        bot.send_message(
            chat_id,
            f"🧹 Berhasil menghapus {count} pesan (oleh @{message.from_user.username or message.from_user.first_name})"
        )

    except Exception as e:
        print("Error purge:", e)
        bot.reply_to(message, "❌ Terjadi kesalahan saat purge pesan.")
# -------------------------
# Core handler (anti spam, badword, virtex, link)
# -------------------------
@bot.message_handler(func=lambda m: True,
                     content_types=['text', 'sticker', 'photo', 'video', 'document', 'animation', 'audio', 'voice'])
def handle_all(message):
    try:
        # ✅ Pastikan pesan punya from_user
        if not hasattr(message, 'from_user') or message.from_user is None:
            return

        chat_id = message.chat.id
        user_id = message.from_user.id
        cfg = get_chat_cfg(chat_id) or {}
        mode = cfg.get("mode", DEFAULT_MODE)

        # 🚫 Abaikan pesan dari bot
        if message.from_user.is_bot:
            return

        # ✅ Abaikan whitelist
        if str(user_id) in [str(u) for u in whitelist.get("users", [])]:
            return

        # ✅ Simpan chat/group kalau belum ada
        try:
            data = load_data()
        except Exception as e:
            logging.exception("Error load data")
            data = {"groups": []}

        groups = data.get("groups", [])
        if chat_id not in groups:
            groups.append(chat_id)
            data["groups"] = groups
            save_data(data)
            print(f"✅ Group {chat_id} tersimpan untuk broadcast")

        # ✅ Ambil teks / caption aman
        text_raw = message.text or getattr(message, "caption", "") or ""
        if not text_raw and message.content_type not in ('photo', 'video', 'document', 'animation'):
            return

        text_clean = normalize_text(text_raw)

        # ==========================
        # 🚦 Cek Mode Dulu
        # ==========================
        if mode in ["bebas"]:
            return

        # ==========================
        # 🔞 FILTER NSFW / 18+
        # ==========================
        kata_18 = [
            "vcs", "bokeh", "bokep", "nude", "seks", "sex", "porno", "porn",
            "jav", "hentai", "ml", "ngentot", "colmek", "masturbasi", "peju",
            "pussy", "boob", "payudara", "pantat", "bugil", "toge", "hot", "desah"
        ]

        if any(k in text_clean.replace(" ", "").replace(".", "") for k in kata_18):
            try:
                bot.delete_message(chat_id, message.message_id)
                bot.send_message(
                    chat_id,
                    f"🚫 Pesan dari @{message.from_user.username or message.from_user.first_name} "
                    "telah dihapus karena mengandung unsur 🔞 *konten dewasa / 18+*.",
                    parse_mode="Markdown"
                )
            except Exception as e:
                print("Error NSFW:", e)
            return

        # ==========================
        # 🎰 FILTER JUDI / TARUHAN ONLINE
        # ==========================
        kata_judi = [
            "slot", "casino", "judi", "bet", "betting", "parlay", "jackpot",
            "scatter", "gacor", "maxwin", "situs", "akun pro", "bo slot",
            "rtp", "pragmatic", "pgsoft", "habanero", "idn", "togel", "chips",
            "deposit", "wd", "spin", "menang terus", "jp", "angka hoki",
            "bettingan", "kasino", "toto", "pasang nomor", "bandar", "bet kecil",
            "link slot", "slot88", "betwin", "winrate", "modal receh", "deposit cepat",
            "jackpot besar", "menang jutaan", "spin gratis", "daftar slot", "login slot"
        ]

        if any(k in text_clean.replace(" ", "").replace(".", "") for k in kata_judi):
            try:
                bot.delete_message(chat_id, message.message_id)
                bot.send_message(
                    chat_id,
                    f"🚫 Pesan dari @{message.from_user.username or message.from_user.first_name} "
                    "telah dihapus karena mengandung unsur 🎰 *judi / taruhan online*.",
                    parse_mode="Markdown"
                )
            except Exception as e:
                print("Error JUDI:", e)
            return

        # ==========================
        # 🤬 FILTER KATA KASAR / TOXIC (dari JSON)
        # ==========================
        try:
            badwords_list = badwords.get(mode, []) if 'badwords' in globals() else []
            if not badwords_list:
                badwords_list = []  # biar aman kalau kosong

            # Bersihin teks biar susah bypass
            text_filter = text_clean.replace(" ", "").replace(".", "").replace(",", "").replace("_", "").replace("-", "")

            if any(k in text_filter for k in badwords_list):
                bot.delete_message(chat_id, message.message_id)
                bot.send_message(
                    chat_id,
                    f"🚫 Pesan dari @{message.from_user.username or message.from_user.first_name} "
                    "telah dihapus karena mengandung 🤬 *kata kasar / toxic*.",
                    parse_mode="Markdown"
                )
                return

        except Exception as e:
            print("Error BADWORD:", e)

        # ==========================
        # ⚙️ Tambahan filter lain di sini kalau mau
        # ==========================

    except Exception as e:
        print("❌ Error di handler utama:", e)

        # ==========================
        # ⚙️ Anti-spam
        # ==========================
        from collections import defaultdict, deque
        global message_times, media_times
        if 'message_times' not in globals():
            message_times = defaultdict(lambda: defaultdict(deque))
        if 'media_times' not in globals():
            media_times = defaultdict(lambda: defaultdict(deque))

        now = time.time()
        dq = message_times[chat_id][user_id]
        dq.append(now)

        while dq and now - dq[0] > 60:
            dq.popleft()

        if len(dq) > SPAM_LIMIT:
            try:
                bot.delete_message(chat_id, message.message_id)
                bot.send_message(
                    chat_id,
                    f"🚫 @{message.from_user.username or message.from_user.first_name}, pesan kamu dihapus karena spam!"
                )
            except Exception as e:
                print("Error spam:", e)
            return

        # ==========================
        # 📎 Media flood (terlalu banyak kirim media)
        # ==========================
        if message.content_type in ('photo', 'video', 'document', 'animation', 'audio', 'voice'):
            mdq = media_times[chat_id][user_id]
            mdq.append(now)

            while mdq and now - mdq[0] > WINDOW_MEDIA:
                mdq.popleft()

            if len(mdq) > MEDIA_LIMIT:
                try:
                    bot.delete_message(chat_id, message.message_id)
                    bot.send_message(
                        chat_id,
                        f"🚫 @{message.from_user.username or message.from_user.first_name}, kamu terlalu sering kirim media!"
                    )
                except Exception as e:
                    print("Error media flood:", e)
                return

        # =========================
        # ⚔️ Cek virtex (kalimat panjang)
        # =========================
        try:
            is_vir, vr = check_virtex(text_raw)
            if is_vir:
                try:
                    bot.delete_message(chat_id, message.message_id)
                    bot.send_message(
                        chat_id,
                        f"🚫 Pesan dari @{message.from_user.username or message.from_user.first_name} terdeteksi sebagai virtex."
                    )
                except Exception as e:
                    print("Error virtex:", e)
                return
        except Exception as e:
            print("⚠️ Error di cek virtex:", e)

        # =========================
        # Bisa tambahkan filter lain / logging / handler lanjut
        # ==========================

    except Exception as e:
        print("⚠️ Error di handle_all:", e)

# -------------------------
# Join handler
# -------------------------
@bot.message_handler(content_types=['new_chat_members'])
def on_user_join(message):
    try:
        chat_id = message.chat.id

        # Simpan ke data.json untuk broadcast
        data = load_data()
        groups = data.get("groups", [])
        if chat_id not in groups:
            groups.append(chat_id)
            data["groups"] = groups
            save_data(data)
            print(f"✅ Group {chat_id} tersimpan untuk broadcast")

        # Flood join & welcome message seperti sebelumnya
        now = time.time()
        qt = join_times[chat_id]
        qt.append(now)

        while qt and now - qt[0] > FLOOD_JOIN_WINDOW:
            qt.popleft()

        if len(qt) > FLOOD_JOIN_LIMIT:
            try:
                bot.send_message(chat_id, "🚨 Mode lockdown: flood join terdeteksi. Mohon tunggu, admin memeriksa.")
            except:
                pass

        cfg = get_chat_cfg(chat_id)
        welcome = cfg.get("welcome", {})
        if welcome.get("enabled", False):
            for u in message.new_chat_members:
                try:
                    txt = welcome.get("text", "Selamat datang {user}!")
                    txt = txt.replace("{user}", u.first_name or "")
                    txt = txt.replace("{group}", message.chat.title or "")
                    bot.send_message(chat_id, txt)
                except:
                    pass

    except Exception:
        logging.exception("on_user_join error")

@bot.chat_member_handler()
def handle_new_chat(update):
    chat = update.chat
    if chat.type in ["group", "supergroup"]:
        db = load_json(DB_FILE, {"chats": []})
        if chat.id not in db["chats"]:
            db["chats"].append(chat.id)
            with open(DB_FILE, "w", encoding="utf-8") as f:
                json.dump(db, f, ensure_ascii=False, indent=2)
            logging.info(f"🆕 Grup baru ditambahkan: {chat.title} ({chat.id})")

# ------------------------- Flask health & scheduler -------------------------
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
