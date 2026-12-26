import json
import os
import time
import threading
from functools import wraps

import telebot
from telebot import types
from flask import Flask

TOKEN = os.environ.get("TOKEN")
if not TOKEN:
    raise SystemExit("Токен не найден. Добавь переменную TOKEN в Render.")

bot = telebot.TeleBot(TOKEN)

DATA_FILE = "kop_data.json"
COOLDOWN = 15
LOCK = threading.RLock()


def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"players": {}, "dug": {}}


data = load_data()


def save_data():
    with LOCK:
        tmp = DATA_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, DATA_FILE)


def sync(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        with LOCK:
            return fn(*a, **kw)
    return wrapper


def get_player(user_id, first_name=None, username=None):
    uid = str(user_id)
    if uid not in data["players"]:
        data["players"][uid] = {
            "name": first_name or "Игрок",
            "username": username,
            "dug_total": 0,
            "inventory": {},
            "last_dig": 0,
        }
    p = data["players"][uid]
    if first_name:
        p["name"] = first_name
    if username:
        p["username"] = username
    return p


def norm_text(m):
    if not m.text:
        return ""
    t = m.text.strip().lower()
    if t.startswith("."):
        t = t[1:].strip()
    return t


def find_target(message):
    if message.reply_to_message:
        u = message.reply_to_message.from_user
        if u.is_bot:
            return None, "❌ Нельзя копать бота."
        if u.id == message.from_user.id:
            return None, "❌ Нельзя копать себя."
        return u, None

    for ent in (getattr(message, "entities", None) or []):
        if ent.type == "text_mention" and getattr(ent, "user", None):
            u = ent.user
            if u.is_bot:
                return None, "❌ Нельзя копать бота."
            if u.id == message.from_user.id:
                return None, "❌ Нельзя копать себя."
            return u, None

    for tok in norm_text(message).split():
        if tok.startswith("@"):
            uname = tok[1:].strip(".,!?;:").lower()
            for uid, pl in data["players"].items():
                if (pl.get("username") or "").lower() == uname:
                    u = types.User(
                        id=int(uid),
                        is_bot=False,
                        first_name=pl.get("name") or "Игрок",
                        username=pl.get("username"),
                    )
                    return u, None
            return None, f"❌ Игрок @{uname} не найден. Пусть он напишет в чат любую команду."

    return None, "⛏ Ответь на сообщение игрока или напиши: копать @username"


@sync
def cmd_dig(message):
    p = get_player(message.from_user.id, message.from_user.first_name, message.from_user.username)

    now = time.time()
    left = COOLDOWN - (now - p["last_dig"])
    if left > 0:
        bot.reply_to(message, f"⏳ Жди ещё {int(left) + 1} сек.")
        return

    target, err = find_target(message)
    if err:
        bot.reply_to(message, err)
        return

    t = get_player(target.id, target.first_name, target.username)
    p["last_dig"] = now
    p["dug_total"] += 1
    p["inventory"][str(target.id)] = p["inventory"].get(str(target.id), 0) + 1
    data["dug"][str(target.id)] = data["dug"].get(str(target.id), 0) + 1
    save_data()

    bot.reply_to(
        message,
        f"⛏ {p['name']} добыл {t['name']}!\n"
        f"📦 В инвентаре: {p['inventory'][str(target.id)]} шт."
    )


@sync
def cmd_inv(message):
    p = get_player(message.from_user.id, message.from_user.first_name, message.from_user.username)

    if not p["inventory"]:
        bot.reply_to(message, "📦 Инвентарь пуст. Копай кого-нибудь!")
        return

    lines = [f"📦 Инвентарь {p['name']}\n"]
    for uid, count in sorted(p["inventory"].items(), key=lambda kv: -kv[1]):
        name = (data["players"].get(uid) or {}).get("name") or "Игрок"
        lines.append(f"⛏ {name}: {count}")
    lines.append(f"\n📊 Всего копок: {p['dug_total']}")
    bot.reply_to(message, "\n".join(lines))


@sync
def cmd_leaders(message):
    players = data["players"]
    if not players:
        bot.reply_to(message, "📊 Лидеров пока нет.")
        return

    top_diggers = sorted(players.items(), key=lambda kv: -kv[1].get("dug_total", 0))[:10]
    lines = ["🏆 Лидеры по копкам\n"]
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    for i, (uid, p) in enumerate(top_diggers, 1):
        lines.append(f"{medals.get(i, str(i) + '.')} {p.get('name') or 'Игрок'} — {p.get('dug_total', 0)}")

    dug = data.get("dug", {})
    if dug:
        top_dug = sorted(dug.items(), key=lambda kv: -kv[1])[:10]
        lines.append("\n🕳 Кого больше всего копали\n")
        for i, (uid, count) in enumerate(top_dug, 1):
            name = (players.get(uid) or {}).get("name") or "Игрок"
            lines.append(f"{medals.get(i, str(i) + '.')} {name} — {count}")

    bot.reply_to(message, "\n".join(lines))


@bot.message_handler(commands=['dig'])
def bot_dig(message):
    cmd_dig(message)


@bot.message_handler(commands=['inv'])
def bot_inv(message):
    cmd_inv(message)


@bot.message_handler(commands=['leaders'])
def bot_leaders(message):
    cmd_leaders(message)


@bot.message_handler(func=lambda m: True)
def handle_text(message):
    text = norm_text(message)

    if text in ("копать", "копаю", "dig"):
        cmd_dig(message)
    elif text in ("инвентарь", "inv", "инв"):
        cmd_inv(message)
    elif text in ("лидеры", "топ", "leaders"):
        cmd_leaders(message)


app = Flask(__name__)


@app.route('/')
@app.route('/health')
def health():
    return "OK"


def run_flask():
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))


threading.Thread(target=run_flask, daemon=True).start()

print("Копатель запущен.")
bot.delete_webhook(drop_pending_updates=True)
bot.infinity_polling(skip_pending=True)
