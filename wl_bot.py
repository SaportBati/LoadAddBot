"""
Whitelist Telegram Bot — single file, self-installing
Управление через inline-кнопки. Команды тоже работают.
"""

# ─── AUTO-INSTALL ──────────────────────────────────────────────────────────────
import subprocess, sys

def _install(pkg):
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", pkg])

try:
    import telebot
except ImportError:
    print("[setup] Устанавливаю pyTelegramBotAPI...")
    _install("pyTelegramBotAPI")
    import telebot

try:
    import requests
except ImportError:
    print("[setup] Устанавливаю requests...")
    _install("requests")
    import requests

# ─── IMPORTS ───────────────────────────────────────────────────────────────────
import os, time, base64, re, logging, json, secrets, string
from datetime import datetime
from telebot import types

# ─── КОНФИГ ────────────────────────────────────────────────────────────────────
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "8947791445:AAGTL9d3Glxmto4zZv_HeKneF_fVjG5emuw")

GITHUB_OWNER      = os.getenv("GITHUB_OWNER",      "SaportBati")
GITHUB_REPO       = os.getenv("GITHUB_REPO",       "report1")
GITHUB_FILE       = os.getenv("GITHUB_FILE",        "users_encrypted.txt")
GITHUB_CODES_FILE = os.getenv("GITHUB_CODES_FILE",  "codes_encrypted.txt")
GITHUB_TOKEN      = os.getenv("GITHUB_TOKEN",       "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")
XOR_KEY           = os.getenv("XOR_KEY",             "SaportBati_SecretKey_2024")

SERVER_NAME       = "Сервер [08]Red-Rock"
ALLOWED_USERNAMES = {"nehtootto", "ars_yann"}
ADMIN_USERNAME    = "nehtootto"   # только он видит /logs

LOG_DIR   = os.getenv("DATA_DIR", "/app/data")
LOG_FILE  = os.path.join(LOG_DIR, "actions.log")
PAGE_SIZE = 100

# ─── LOGGING ───────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

# ─── СОСТОЯНИЕ ОЖИДАНИЯ ВВОДА ──────────────────────────────────────────────────
# user_id -> {"action": str, "data": dict}
PENDING = {}

# ─── ЛОГИРОВАНИЕ ДЕЙСТВИЙ ──────────────────────────────────────────────────────

def log_action(user, action: str, detail: str = ""):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        now_str  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        username = f"@{user.username}" if user.username else f"id:{user.id}"
        line     = f"[{now_str}] {username} (id={user.id}) | {action}"
        if detail:
            line += f" | {detail}"
        line += "\n"
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception as e:
        log.warning(f"Лог не записан: {e}")

# ─── ДОСТУП ────────────────────────────────────────────────────────────────────

def has_access(user) -> bool:
    return (user.username or "").lower() in ALLOWED_USERNAMES

def is_admin(user) -> bool:
    return (user.username or "").lower() == ADMIN_USERNAME

# ─── ШИФРОВАНИЕ ────────────────────────────────────────────────────────────────

def xor_crypt(data: bytes, key: str) -> bytes:
    kb = key.encode("utf-8")
    return bytes(b ^ kb[i % len(kb)] for i, b in enumerate(data))

def _to_bytes(s: str) -> bytes:
    try:    return s.encode("cp1251")
    except: return s.encode("utf-8")

def _from_bytes(b: bytes) -> str:
    try:    return b.decode("cp1251")
    except: return b.decode("utf-8", errors="replace")

def decrypt_entry(line: str) -> str:
    s = line.strip().replace("\n","").replace("\r","")
    s += "=" * ((4 - len(s) % 4) % 4)
    return _from_bytes(xor_crypt(base64.b64decode(s), XOR_KEY))

def encrypt_entry(entry: str) -> str:
    return base64.b64encode(xor_crypt(_to_bytes(entry), XOR_KEY)).decode("ascii")

# ─── GITHUB ────────────────────────────────────────────────────────────────────

GH_HEADERS = {
    "Authorization": f"token {GITHUB_TOKEN}",
    "User-Agent": "TelegramBot",
    "Accept": "application/vnd.github.v3+json",
}
GH_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/{GITHUB_FILE}"

def github_fetch():
    r = requests.get(GH_URL, headers=GH_HEADERS, timeout=15)
    if r.status_code != 200:
        raise RuntimeError(f"GitHub GET {r.status_code}")
    d   = r.json()
    raw = base64.b64decode(d["content"]).decode("utf-8", errors="replace")
    return d["sha"], [decrypt_entry(ln) for ln in raw.splitlines() if ln.strip()]

def github_push(sha, entries, message):
    lines  = [encrypt_entry(e) for e in entries]
    fb     = ("\n".join(lines) + "\n").encode("utf-8")
    raw    = base64.b64encode(fb).decode("ascii")
    chunked = "\n".join(raw[i:i+60] for i in range(0, len(raw), 60)) + "\n"
    r = requests.put(GH_URL, headers=GH_HEADERS,
                     json={"message": message, "content": chunked, "sha": sha}, timeout=15)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"GitHub PUT {r.status_code}: {r.text[:200]}")

# ─── КОДЫ ДОСТУПА — GITHUB ─────────────────────────────────────────────────────

GH_CODES_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/{GITHUB_CODES_FILE}"

def codes_fetch() -> tuple:
    """Возвращает (sha_or_None, dict {code: {"days":int|0,"used":bool,"created":str}})"""
    r = requests.get(GH_CODES_URL, headers=GH_HEADERS, timeout=15)
    if r.status_code == 404:
        return None, {}
    if r.status_code != 200:
        raise RuntimeError(f"GitHub GET codes {r.status_code}")
    d   = r.json()
    raw = base64.b64decode(d["content"]).decode("utf-8", errors="replace").strip()
    sha = d["sha"]
    if not raw:
        return sha, {}
    decrypted = _from_bytes(xor_crypt(base64.b64decode(
        raw + "=" * ((4 - len(raw) % 4) % 4)
    ), XOR_KEY))
    try:
        return sha, json.loads(decrypted)
    except Exception:
        return sha, {}

def codes_push(sha, codes_dict: dict, message: str):
    payload  = json.dumps(codes_dict, ensure_ascii=False)
    enc_b64  = base64.b64encode(xor_crypt(_to_bytes(payload), XOR_KEY)).decode("ascii")
    raw      = base64.b64encode(enc_b64.encode("utf-8")).decode("ascii")
    chunked  = "\n".join(raw[i:i+60] for i in range(0, len(raw), 60)) + "\n"
    body = {"message": message, "content": chunked}
    if sha:
        body["sha"] = sha
    r = requests.put(GH_CODES_URL, headers=GH_HEADERS, json=body, timeout=15)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"GitHub PUT codes {r.status_code}: {r.text[:200]}")

# ─── ГЕНЕРАЦИЯ И ПРОВЕРКА КОДОВ ────────────────────────────────────────────────

def generate_code() -> str:
    """XXXX-XXXX-XXXX-XXXX из заглавных букв и цифр."""
    alphabet = string.ascii_uppercase + string.digits
    groups   = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4)]
    return "-".join(groups)

def validate_and_use_code(code: str) -> tuple:
    """
    Проверяет код. Если валиден и не использован — помечает как использованный.
    Возвращает (ok: bool, days: int|0, error_msg: str|None)
    days=0 означает вечную подписку.
    """
    code = code.upper().strip()
    sha, codes = codes_fetch()
    if code not in codes:
        return False, 0, "❌ Код не найден."
    entry = codes[code]
    if entry.get("used"):
        return False, 0, "❌ Код уже был использован."
    # Помечаем как использованный
    codes[code]["used"]    = True
    codes[code]["used_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    codes_push(sha, codes, f"UseCode: {code}")
    return True, entry.get("days", 0), None



def parse_entry(entry: str):
    p = entry.split("|")
    nick   = p[0] if p else entry
    ts     = int(p[1]) if len(p) > 1 and p[1].lstrip("-").isdigit() else 0
    prefix = p[2] if len(p) > 2 and p[2] else None
    color  = p[3] if len(p) > 3 and p[3] else None
    return nick, ts, prefix, color

def make_entry(nick, ts, prefix, color):
    s = f"{nick}|{ts}"
    if prefix or color: s += f"|{prefix or ''}"
    if color:           s += f"|{color}"
    return s

def is_expired(ts):   return ts != 0 and time.time() > ts
def strip_tag(name):
    m = re.match(r"^\[\d+\](.+)$", name)
    return m.group(1) if m else name

def parse_time_arg(s):
    total, found = 0, False
    for num, unit in re.findall(r"(\d+)([hHdD])", s):
        found = True
        total += int(num) * (3600 if unit.lower() == "h" else 86400)
    return total if found else None

def fmt_expire(ts):
    return "♾ безлимит" if ts == 0 else datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")

def fmt_left(ts):
    left = int(ts - time.time())
    if left <= 0: return "истекла"
    d, h, m = left//86400, (left%86400)//3600, (left%3600)//60
    if d: return f"{d}д {h}ч"
    if h: return f"{h}ч {m}м"
    return f"{m}м"

# ─── БОТ ───────────────────────────────────────────────────────────────────────

bot = telebot.TeleBot(TELEGRAM_TOKEN, parse_mode="HTML")

def send(cid, text, **kw):
    for i in range(0, max(len(text), 1), 4000):
        bot.send_message(cid, text[i:i+4000], **kw)

# ═══════════════════════════════════════════════════════════════════════════════
# ГЛАВНОЕ МЕНЮ
# ═══════════════════════════════════════════════════════════════════════════════

def main_menu_markup(user):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("📋 Список",      callback_data="menu:list"),
        types.InlineKeyboardButton("🔍 Найти ника",  callback_data="menu:check"),
    )
    kb.add(
        types.InlineKeyboardButton("➕ Добавить",    callback_data="menu:add"),
        types.InlineKeyboardButton("🗑 Удалить",     callback_data="menu:del"),
    )
    kb.add(
        types.InlineKeyboardButton("🏷 Префикс",    callback_data="menu:setprefix"),
        types.InlineKeyboardButton("🎨 Цвет",       callback_data="menu:setcolor"),
    )
    if is_admin(user):
        kb.add(types.InlineKeyboardButton("📂 Логи", callback_data="menu:logs"))
    return kb

def send_main_menu(chat_id, user, text=None):
    header = (
        f"🖥 <b>{SERVER_NAME}</b>\n"
        f"👤 @{user.username}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Выберите действие:"
    )
    bot.send_message(chat_id, text or header, reply_markup=main_menu_markup(user))

def edit_main_menu(chat_id, msg_id, user, text=None):
    header = (
        f"🖥 <b>{SERVER_NAME}</b>\n"
        f"👤 @{user.username}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Выберите действие:"
    )
    try:
        bot.edit_message_text(text or header, chat_id, msg_id,
                              reply_markup=main_menu_markup(user), parse_mode="HTML")
    except Exception:
        send_main_menu(chat_id, user, text or header)

# ═══════════════════════════════════════════════════════════════════════════════
# /start
# ═══════════════════════════════════════════════════════════════════════════════

@bot.message_handler(commands=["start"])
def cmd_start(m):
    user = m.from_user
    if not has_access(user):
        log_action(user, "/start", "нет доступа")
        return bot.send_message(m.chat.id, "🚫 <b>Нет доступа</b>\n\nВаш аккаунт заблокирован.")
    log_action(user, "/start")
    send_main_menu(m.chat.id, user)

# ═══════════════════════════════════════════════════════════════════════════════
# ОБРАБОТЧИК ТЕКСТА — ответы на ForceReply
# ═══════════════════════════════════════════════════════════════════════════════

@bot.message_handler(func=lambda m: True, content_types=["text"])
def handle_text(m):
    user = m.from_user
    if not has_access(user):
        return bot.reply_to(m, "🚫 <b>Доступ заблокирован.</b>")

    uid = user.id

    # ── Команды текстом (для совместимости) ────────────────────────────────────
    text = m.text or ""
    if text.startswith("/"):
        cmd = text.split()[0].lstrip("/").split("@")[0].lower()
        if cmd == "list":
            return do_list(m.chat.id, user)
        if cmd == "add":
            rest = text.split(maxsplit=1)
            if len(rest) > 1:
                return do_add_parse(m.chat.id, user, rest[1])
            return ask_input(m.chat.id, uid, "add_nick", "Введите ник игрока:")
        if cmd == "del":
            rest = text.split(maxsplit=1)
            if len(rest) > 1:
                return do_del(m.chat.id, user, rest[1].strip())
            return ask_input(m.chat.id, uid, "del_nick", "Введите ник для удаления:")
        if cmd == "check":
            rest = text.split(maxsplit=1)
            if len(rest) > 1:
                return do_check(m.chat.id, user, rest[1].strip())
            return ask_input(m.chat.id, uid, "check_nick", "Введите ник для поиска:")
        if cmd == "setprefix":
            rest = text.split(maxsplit=2)
            if len(rest) == 3:
                return do_setprefix(m.chat.id, user, rest[1], None if rest[2]=="-" else rest[2])
        if cmd == "setcolor":
            rest = text.split(maxsplit=2)
            if len(rest) == 3:
                return do_setcolor(m.chat.id, user, rest[1], None if rest[2]=="-" else rest[2])
        if cmd == "logs" and is_admin(user):
            return show_logs_picker(m.chat.id, m.message_id)
        if cmd in ("newcode", "newcode30") and is_admin(user):
            rest  = text.split(maxsplit=1)
            count = 1
            if len(rest) > 1 and rest[1].strip().isdigit():
                count = max(1, min(int(rest[1].strip()), 200))
            days = 30 if cmd == "newcode30" else 0
            return do_newcodes(m.chat.id, user, count, days)
        if cmd == "menu":
            return send_main_menu(m.chat.id, user)
        log_action(user, "unknown_cmd", text[:50])
        return bot.reply_to(m, "❓ Нажмите /start для открытия меню.")

    # ── Ожидаем ввод от пользователя (ForceReply) ─────────────────────────────
    if uid not in PENDING:
        return  # игнорируем произвольный текст

    state  = PENDING.pop(uid)
    action = state["action"]
    data   = state.get("data", {})

    # --- Шаг 1: ник введён (или КОД НИК) ---
    if action == "add_nick":
        raw_input = text.strip()
        CODE_RE   = re.compile(r"^([A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})\s+(.+)$", re.IGNORECASE)
        m_code    = CODE_RE.match(raw_input)
        if m_code:
            # Пользователь ввёл КОД НИК сразу
            code, nick = m_code.group(1).upper(), m_code.group(2).strip()
            ok, days, err = validate_and_use_code(code)
            if not ok:
                bot.send_message(m.chat.id, err)
                PENDING[uid] = state  # повторяем шаг
                return
            log_action(user, "code_used", f"{code} -> {nick} (days={days})")
            expire_s = days * 86400
            PENDING[uid] = {"action": "add_prefix", "data": {"nick": nick, "expire_s": expire_s, "is_ext": False}}
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton("⏭ Пропустить", callback_data="add:skip_prefix"))
            kind_str = "♾ безлимит" if days == 0 else f"{days} дн."
            bot.send_message(m.chat.id,
                f"🔑 Код принят! Ник: <b>{nick}</b> | Срок: <b>{kind_str}</b>\n\n"
                "Введите <b>префикс</b> или нажмите «Пропустить»:",
                reply_markup=kb)
        else:
            nick = raw_input
            PENDING[uid] = {"action": "add_time", "data": {"nick": nick}}
            ask_input(m.chat.id, uid, None,
                f"Ник: <b>{nick}</b>\n\nВведите срок подписки:\n"
                "• <code>5h</code> — 5 часов\n"
                "• <code>3d</code> — 3 дня\n"
                "• <code>2d12h</code> — 2 дня 12 часов\n"
                "• <code>+3d</code> — продлить на 3 дня\n"
                "• <code>0</code> или <code>-</code> — безлимит\n\n"
                "💡 Или введи <b>КОД НИК</b> чтобы активировать ключ.",
                already_pending=True)

    elif action == "add_time":
        nick    = data["nick"]
        raw     = text.strip()
        is_ext  = raw.startswith("+")
        ts_str  = raw[1:] if is_ext else raw
        if ts_str in ("0", "-", ""):
            expire_s = 0
        else:
            expire_s = parse_time_arg(ts_str)
            if expire_s is None:
                bot.send_message(m.chat.id, "❌ Неверный формат. Попробуй ещё раз: <code>3d</code>, <code>5h</code>, <code>0</code>")
                PENDING[uid] = state
                return
        PENDING[uid] = {"action": "add_prefix", "data": {"nick": nick, "expire_s": expire_s, "is_ext": is_ext}}
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⏭ Пропустить", callback_data="add:skip_prefix"))
        bot.send_message(m.chat.id,
            f"Ник: <b>{nick}</b> | Срок: <b>{fmt_expire(int(time.time()+expire_s) if expire_s else 0)}</b>\n\n"
            "Введите <b>префикс</b> (например: <code>Тестер</code>) или нажмите «Пропустить»:",
            reply_markup=kb)

    elif action == "add_prefix":
        nick     = data["nick"]
        expire_s = data["expire_s"]
        is_ext   = data["is_ext"]
        prefix   = text.strip() or None
        PENDING[uid] = {"action": "add_color", "data": {"nick": nick, "expire_s": expire_s, "is_ext": is_ext, "prefix": prefix}}
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⏭ Пропустить", callback_data="add:skip_color"))
        bot.send_message(m.chat.id,
            f"Ник: <b>{nick}</b> | Префикс: <b>{prefix or '—'}</b>\n\n"
            "Введите <b>цвет</b> в формате <code>#RRGGBB</code> (например: <code>#00FF00</code>) или нажмите «Пропустить»:",
            reply_markup=kb)

    elif action == "add_color":
        raw_color = text.strip()
        if raw_color and not re.match(r"^#[0-9A-Fa-f]{6}$", raw_color):
            bot.send_message(m.chat.id, "❌ Неверный формат. Используй <code>#RRGGBB</code> или нажми «Пропустить».")
            PENDING[uid] = state
            return
        color = raw_color.upper() if raw_color else None
        do_add_final(m.chat.id, user, data["nick"], data["expire_s"], data["is_ext"], data["prefix"], color)

    elif action == "add_color_skip":
        do_add_final(m.chat.id, user, data["nick"], data["expire_s"], data["is_ext"], data["prefix"], None)

    elif action == "del_nick":
        do_del(m.chat.id, user, text.strip())

    elif action == "check_nick":
        do_check(m.chat.id, user, text.strip())

    elif action == "setprefix_nick":
        nick = text.strip()
        PENDING[uid] = {"action": "setprefix_val", "data": {"nick": nick}}
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🗑 Удалить префикс", callback_data=f"setprefix:del:{nick}"))
        bot.send_message(m.chat.id,
            f"Ник: <b>{nick}</b>\n\nВведите новый префикс:", reply_markup=kb)

    elif action == "setprefix_val":
        do_setprefix(m.chat.id, user, data["nick"], text.strip() or None)

    elif action == "setcolor_nick":
        nick = text.strip()
        PENDING[uid] = {"action": "setcolor_val", "data": {"nick": nick}}
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🗑 Сбросить цвет", callback_data=f"setcolor:del:{nick}"))
        bot.send_message(m.chat.id,
            f"Ник: <b>{nick}</b>\n\nВведите цвет <code>#RRGGBB</code>:", reply_markup=kb)

    elif action == "setcolor_val":
        raw_color = text.strip()
        if not re.match(r"^#[0-9A-Fa-f]{6}$", raw_color):
            bot.send_message(m.chat.id, "❌ Неверный формат. Используй <code>#RRGGBB</code>")
            PENDING[uid] = state
            return
        do_setcolor(m.chat.id, user, data["nick"], raw_color.upper())

    elif action == "logs_date":
        show_logs_picker(m.chat.id, None, manual_date=text.strip())


def ask_input(chat_id, uid, next_action, prompt, already_pending=False):
    if next_action and not already_pending:
        PENDING[uid] = {"action": next_action}
    bot.send_message(chat_id, prompt, reply_markup=types.ForceReply(selective=False))

# ═══════════════════════════════════════════════════════════════════════════════
# CALLBACK — главное меню
# ═══════════════════════════════════════════════════════════════════════════════

@bot.callback_query_handler(func=lambda c: c.data.startswith("menu:"))
def cb_menu(c: types.CallbackQuery):
    user = c.from_user
    bot.answer_callback_query(c.id)
    if not has_access(user):
        return

    action = c.data.split(":")[1]
    uid    = user.id
    cid    = c.message.chat.id

    if action == "list":
        bot.edit_message_text("⏳ Загружаю список...", cid, c.message.message_id)
        do_list(cid, user, edit_msg=c.message.message_id)

    elif action == "check":
        PENDING[uid] = {"action": "check_nick"}
        bot.edit_message_text("🔍 Введите ник для поиска:", cid, c.message.message_id,
                              reply_markup=back_btn())

    elif action == "add":
        PENDING[uid] = {"action": "add_nick"}
        bot.edit_message_text(
            "➕ <b>Добавление игрока</b>\n\nВведите <b>ник</b> игрока:",
            cid, c.message.message_id, reply_markup=back_btn())

    elif action == "del":
        PENDING[uid] = {"action": "del_nick"}
        bot.edit_message_text("🗑 Введите ник для удаления:", cid, c.message.message_id,
                              reply_markup=back_btn())

    elif action == "setprefix":
        PENDING[uid] = {"action": "setprefix_nick"}
        bot.edit_message_text("🏷 Введите ник, которому меняем префикс:", cid, c.message.message_id,
                              reply_markup=back_btn())

    elif action == "setcolor":
        PENDING[uid] = {"action": "setcolor_nick"}
        bot.edit_message_text("🎨 Введите ник, которому меняем цвет:", cid, c.message.message_id,
                              reply_markup=back_btn())

    elif action == "logs" and is_admin(user):
        log_action(user, "/logs")
        show_logs_picker(cid, c.message.message_id)

    elif action == "back":
        PENDING.pop(uid, None)
        edit_main_menu(cid, c.message.message_id, user)


def back_btn():
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("◀️ Назад", callback_data="menu:back"))
    return kb

# ═══════════════════════════════════════════════════════════════════════════════
# CALLBACK — пропуск шагов добавления
# ═══════════════════════════════════════════════════════════════════════════════

@bot.callback_query_handler(func=lambda c: c.data.startswith("add:"))
def cb_add(c: types.CallbackQuery):
    user = c.from_user
    bot.answer_callback_query(c.id)
    if not has_access(user): return
    uid  = user.id
    cid  = c.message.chat.id
    act  = c.data.split(":")[1]

    if uid not in PENDING: return
    state = PENDING[uid]

    if act == "skip_prefix":
        data = state["data"]
        PENDING[uid] = {"action": "add_color", "data": {**data, "prefix": None}}
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("⏭ Пропустить", callback_data="add:skip_color"))
        bot.send_message(cid,
            f"Ник: <b>{data['nick']}</b> | Префикс: <b>—</b>\n\n"
            "Введите <b>цвет</b> в формате <code>#RRGGBB</code> или нажмите «Пропустить»:",
            reply_markup=kb)

    elif act == "skip_color":
        data = state["data"]
        PENDING.pop(uid, None)
        do_add_final(cid, user, data["nick"], data["expire_s"], data["is_ext"], data.get("prefix"), None)

# ═══════════════════════════════════════════════════════════════════════════════
# CALLBACK — быстрые действия из списка
# ═══════════════════════════════════════════════════════════════════════════════

@bot.callback_query_handler(func=lambda c: c.data.startswith("entry:"))
def cb_entry(c: types.CallbackQuery):
    user = c.from_user
    bot.answer_callback_query(c.id)
    if not has_access(user): return
    uid = user.id
    cid = c.message.chat.id

    parts  = c.data.split(":", 2)
    action = parts[1]
    nick   = parts[2] if len(parts) > 2 else ""

    if action == "info":
        do_check_by_nick(cid, user, nick, edit_msg=None)

    elif action == "del":
        kb = types.InlineKeyboardMarkup()
        kb.row(
            types.InlineKeyboardButton("✅ Да, удалить", callback_data=f"entry:del_ok:{nick}"),
            types.InlineKeyboardButton("❌ Отмена",      callback_data=f"entry:cancel:{nick}"),
        )
        bot.send_message(cid, f"Удалить <b>{nick}</b> из списка?", reply_markup=kb)

    elif action == "del_ok":
        do_del(cid, user, nick)

    elif action == "extend":
        PENDING[uid] = {"action": "add_time", "data": {"nick": nick, "is_ext": True}}
        bot.send_message(cid,
            f"Продление для <b>{nick}</b>\n\nВведите срок:\n"
            "<code>5h</code> / <code>3d</code> / <code>2d12h</code>",
            reply_markup=types.ForceReply(selective=False))

    elif action == "cancel":
        bot.send_message(cid, "Отменено.")

    elif action == "back_list":
        do_list(cid, user)

# ═══════════════════════════════════════════════════════════════════════════════
# CALLBACK — setprefix / setcolor быстро
# ═══════════════════════════════════════════════════════════════════════════════

@bot.callback_query_handler(func=lambda c: c.data.startswith("setprefix:"))
def cb_setprefix(c: types.CallbackQuery):
    user = c.from_user
    bot.answer_callback_query(c.id)
    if not has_access(user): return
    parts  = c.data.split(":", 2)
    action = parts[1]
    nick   = parts[2] if len(parts) > 2 else ""
    if action == "del":
        PENDING.pop(user.id, None)
        do_setprefix(c.message.chat.id, user, nick, None)

@bot.callback_query_handler(func=lambda c: c.data.startswith("setcolor:"))
def cb_setcolor(c: types.CallbackQuery):
    user = c.from_user
    bot.answer_callback_query(c.id)
    if not has_access(user): return
    parts  = c.data.split(":", 2)
    action = parts[1]
    nick   = parts[2] if len(parts) > 2 else ""
    if action == "del":
        PENDING.pop(user.id, None)
        do_setcolor(c.message.chat.id, user, nick, None)

# ═══════════════════════════════════════════════════════════════════════════════
# БИЗНЕС-ЛОГИКА
# ═══════════════════════════════════════════════════════════════════════════════

def do_list(chat_id, user, edit_msg=None):
    log_action(user, "list")
    try:
        sha, entries = github_fetch()
    except Exception as e:
        txt = f"❌ Ошибка загрузки: {e}"
        if edit_msg:
            bot.edit_message_text(txt, chat_id, edit_msg)
        else:
            bot.send_message(chat_id, txt)
        return

    if not entries:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("➕ Добавить первого", callback_data="menu:add"))
        kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
        txt = "📋 <b>Список пуст.</b>"
        if edit_msg:
            bot.edit_message_text(txt, chat_id, edit_msg, reply_markup=kb)
        else:
            bot.send_message(chat_id, txt, reply_markup=kb)
        return

    active, expired = [], []
    for e in entries:
        (expired if is_expired(parse_entry(e)[1]) else active).append(e)

    # Строим текст
    lines = [f"<b>📋 Список подписок</b> — {len(active)} акт. / {len(expired)} истёкших\n"]
    for i, e in enumerate(active, 1):
        n, ts, p, c = parse_entry(e)
        pstr = f" [<b>{p}</b>]" if p else ""
        cstr = f" <code>{c}</code>" if c else ""
        tstr = "♾" if ts == 0 else f"до {fmt_expire(ts)} ({fmt_left(ts)})"
        lines.append(f"<b>{i}.</b> {n}{pstr}{cstr} — {tstr}")
    if expired:
        lines.append("\n<i>— Истёкшие —</i>")
        for i, e in enumerate(expired, 1):
            n, ts, p, c = parse_entry(e)
            pstr = f" [{p}]" if p else ""
            lines.append(f"<b>{i}.</b> {n}{pstr} — ❌ {fmt_expire(ts)}")

    # Кнопки быстрого доступа к записям (активные, макс 10)
    kb = types.InlineKeyboardMarkup(row_width=2)
    for e in active[:10]:
        n = parse_entry(e)[0]
        short = n[:15] + "…" if len(n) > 15 else n
        kb.row(
            types.InlineKeyboardButton(f"🔍 {short}", callback_data=f"entry:info:{n}"),
            types.InlineKeyboardButton(f"🗑 {short}", callback_data=f"entry:del:{n}"),
        )
    kb.add(types.InlineKeyboardButton("➕ Добавить", callback_data="menu:add"))
    kb.add(types.InlineKeyboardButton("◀️ Меню",    callback_data="menu:back"))

    full_text = "\n".join(lines)
    # Если список большой — шлём как обычное сообщение
    if edit_msg and len(full_text) < 3800:
        try:
            bot.edit_message_text(full_text, chat_id, edit_msg,
                                  reply_markup=kb, parse_mode="HTML")
            return
        except Exception:
            pass
    for chunk_start in range(0, len(full_text), 3800):
        chunk = full_text[chunk_start:chunk_start+3800]
        is_last = (chunk_start + 3800 >= len(full_text))
        bot.send_message(chat_id, chunk, reply_markup=kb if is_last else None, parse_mode="HTML")


def do_check(chat_id, user, nick):
    log_action(user, "check", nick)
    do_check_by_nick(chat_id, user, nick)

def do_check_by_nick(chat_id, user, nick, edit_msg=None):
    try:
        sha, entries = github_fetch()
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка: {e}")

    clean = strip_tag(nick).lower()
    hit   = None
    for e in entries:
        en, ets, ep, ec = parse_entry(e)
        if strip_tag(en).lower() == clean:
            hit = (en, ets, ep, ec); break

    if not hit:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("➕ Добавить этого ника", callback_data="menu:add"))
        kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
        return bot.send_message(chat_id, f"❌ Ник <b>{nick}</b> не найден.", reply_markup=kb)

    en, ets, ep, ec = hit
    if is_expired(ets):   status = "❌ Истекла"
    elif ets == 0:        status = "♾ Безлимит"
    else:                 status = f"✅ Активна ({fmt_left(ets)})"

    txt = (f"<b>🔍 {en}</b>\n"
           f"Статус: {status}\n"
           f"Срок: {fmt_expire(ets)}")
    if ep: txt += f"\nПрефикс: [<b>{ep}</b>]"
    if ec: txt += f"\nЦвет: <code>{ec}</code>"

    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(
        types.InlineKeyboardButton("⏳ Продлить",    callback_data=f"entry:extend:{en}"),
        types.InlineKeyboardButton("🗑 Удалить",     callback_data=f"entry:del:{en}"),
    )
    kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
    bot.send_message(chat_id, txt, reply_markup=kb)


def do_add_parse(chat_id, user, args_str):
    """Парсим аргументы /add и сразу добавляем (командный режим).
    Синтаксис: /add [КОД] НИК [срок] [префикс] [#цвет]
    Если КОД указан (формат XXXX-XXXX-XXXX-XXXX), срок берётся из кода.
    """
    tokens   = args_str.split()
    code     = None
    expire_s = 0
    is_ext   = False
    prefix   = None
    color    = None

    # Определяем, первый токен — это код или ник
    CODE_RE = re.compile(r"^[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$", re.IGNORECASE)
    if tokens and CODE_RE.match(tokens[0]):
        code   = tokens[0].upper()
        tokens = tokens[1:]

    if not tokens:
        return bot.send_message(chat_id, "❌ Укажи ник: <code>/add КОД НИК</code>")
    nick = tokens[0]

    if code:
        # Проверяем и используем код
        ok, days, err = validate_and_use_code(code)
        if not ok:
            return bot.send_message(chat_id, err)
        expire_s = days * 86400  # 0 если вечная
        log_action(user, "code_used", f"{code} -> {nick} (days={days})")
    else:
        for tok in tokens[1:]:
            if re.match(r"^#[0-9A-Fa-f]{6}$", tok):    color = tok.upper()
            elif re.match(r"^\+?[\d]+[hHdD]", tok):
                ts = tok
                if ts.startswith("+"): is_ext, ts = True, ts[1:]
                p = parse_time_arg(ts)
                if p: expire_s = p
            else: prefix = tok

    do_add_final(chat_id, user, nick, expire_s, is_ext, prefix, color)


def do_add_final(chat_id, user, nick, expire_s, is_ext, prefix, color):
    log_action(user, "add", nick)
    try:
        sha, entries = github_fetch()
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка загрузки: {e}")

    clean    = strip_tag(nick).lower()
    new_list = []
    was_found = False
    old_ts    = None
    for e in entries:
        en, ets, ep, ec = parse_entry(e)
        if strip_tag(en).lower() == clean:
            was_found = True; old_ts = ets
        elif not is_expired(ets):
            new_list.append(e)

    expire_ts = 0
    if expire_s and expire_s > 0:
        if is_ext and was_found and old_ts and old_ts != 0:
            base = old_ts if old_ts > time.time() else int(time.time())
            expire_ts = int(base + expire_s)
        else:
            expire_ts = int(time.time() + expire_s)

    new_list.append(make_entry(nick, expire_ts, prefix, color))
    msg = "Extend" if (is_ext and was_found) else ("Update" if was_found else "Add")
    try:
        github_push(sha, new_list, f"{msg}: {nick}")
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка сохранения: {e}")

    pstr = f" | [<b>{prefix}</b>]" if prefix else ""
    cstr = f" <code>{color}</code>" if color else ""
    if is_ext and was_found: res = f"Продлена до <b>{fmt_expire(expire_ts)}</b>"
    elif was_found:          res = f"Обновлена. Срок: <b>{fmt_expire(expire_ts)}</b>"
    else:                    res = f"Добавлен. Срок: <b>{fmt_expire(expire_ts)}</b>"

    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.row(
        types.InlineKeyboardButton("🔍 Инфо",    callback_data=f"entry:info:{nick}"),
        types.InlineKeyboardButton("🗑 Удалить", callback_data=f"entry:del:{nick}"),
    )
    kb.add(types.InlineKeyboardButton("➕ Добавить ещё", callback_data="menu:add"))
    kb.add(types.InlineKeyboardButton("◀️ Меню",         callback_data="menu:back"))
    bot.send_message(chat_id, f"✅ <b>{nick}</b>{pstr}{cstr}\n{res}", reply_markup=kb)
    send_main_menu(chat_id, user)


def do_newcodes(chat_id, user, count: int, days: int):
    """Генерирует count ключей. days=0 — вечные, days=30 — на 30 дней."""
    log_action(user, "newcode", f"count={count} days={days}")
    try:
        sha, codes = codes_fetch()
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка загрузки кодов: {e}")

    new_codes = []
    existing  = set(codes.keys())
    for _ in range(count):
        while True:
            c = generate_code()
            if c not in existing:
                existing.add(c)
                break
        codes[c] = {
            "days":    days,
            "used":    False,
            "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        new_codes.append(c)

    try:
        codes_push(sha, codes, f"NewCodes: {count} x {'eternal' if days==0 else f'{days}d'}")
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка сохранения: {e}")

    kind  = "♾ вечная" if days == 0 else f"📅 {days} дней"
    header = f"🔑 <b>Сгенерировано {count} код(а/ов)</b> [{kind}]:\n\n"
    # Разбиваем на чанки по 40 кодов на сообщение
    chunk_size = 40
    for i in range(0, len(new_codes), chunk_size):
        chunk = new_codes[i:i+chunk_size]
        body  = "\n".join(f"<code>{c}</code>" for c in chunk)
        bot.send_message(chat_id, (header if i == 0 else "") + body)


def do_del(chat_id, user, nick):
    log_action(user, "del", nick)
    try:
        sha, entries = github_fetch()
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка загрузки: {e}")

    clean    = strip_tag(nick).lower()
    new_list = [e for e in entries if strip_tag(parse_entry(e)[0]).lower() != clean]
    if len(new_list) == len(entries):
        return bot.send_message(chat_id, f"⚠️ Ник <b>{nick}</b> не найден.")

    try:
        github_push(sha, new_list, f"Remove: {nick}")
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка: {e}")

    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
    bot.send_message(chat_id, f"🗑 <b>{nick}</b> удалён.", reply_markup=kb)
    send_main_menu(chat_id, user)


def do_setprefix(chat_id, user, nick, new_prefix):
    log_action(user, "setprefix", f"{nick} -> {new_prefix}")
    try:
        sha, entries = github_fetch()
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка: {e}")

    clean    = strip_tag(nick).lower()
    new_list = []
    found    = False
    for e in entries:
        en, ets, ep, ec = parse_entry(e)
        if strip_tag(en).lower() == clean:
            found = True
            new_list.append(make_entry(en, ets, new_prefix, ec))
        else:
            new_list.append(e)

    if not found:
        return bot.send_message(chat_id, f"❌ Ник <b>{nick}</b> не найден.")

    try:
        github_push(sha, new_list, f"SetPrefix: {nick}")
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка: {e}")

    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
    if new_prefix:
        bot.send_message(chat_id, f"✅ Префикс для <b>{nick}</b> → [<b>{new_prefix}</b>].", reply_markup=kb)
    else:
        bot.send_message(chat_id, f"✅ Префикс для <b>{nick}</b> удалён.", reply_markup=kb)
    send_main_menu(chat_id, user)


def do_setcolor(chat_id, user, nick, new_color):
    log_action(user, "setcolor", f"{nick} -> {new_color}")
    try:
        sha, entries = github_fetch()
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка: {e}")

    clean    = strip_tag(nick).lower()
    new_list = []
    found    = False
    for e in entries:
        en, ets, ep, ec = parse_entry(e)
        if strip_tag(en).lower() == clean:
            found = True
            new_list.append(make_entry(en, ets, ep, new_color))
        else:
            new_list.append(e)

    if not found:
        return bot.send_message(chat_id, f"❌ Ник <b>{nick}</b> не найден.")

    try:
        github_push(sha, new_list, f"SetColor: {nick}")
    except Exception as e:
        return bot.send_message(chat_id, f"❌ Ошибка: {e}")

    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
    if new_color:
        bot.send_message(chat_id, f"✅ Цвет для <b>{nick}</b> → <code>{new_color}</code>.", reply_markup=kb)
    else:
        bot.send_message(chat_id, f"✅ Цвет для <b>{nick}</b> сброшен.", reply_markup=kb)
    send_main_menu(chat_id, user)

# ═══════════════════════════════════════════════════════════════════════════════
# ЛОГИ (только @NehtoOtto)
# ═══════════════════════════════════════════════════════════════════════════════

def show_logs_picker(chat_id, msg_id, manual_date=None):
    today_str = datetime.now().strftime("%d.%m.%Y")
    yest_str  = datetime.fromtimestamp(time.time() - 86400).strftime("%d.%m.%Y")

    if manual_date:
        return _send_logs_page(chat_id, manual_date, 1)

    kb = types.InlineKeyboardMarkup()
    kb.row(
        types.InlineKeyboardButton(f"📅 Сегодня ({today_str})", callback_data=f"logs|{today_str}|1"),
        types.InlineKeyboardButton(f"📅 Вчера ({yest_str})",   callback_data=f"logs|{yest_str}|1"),
    )
    kb.add(types.InlineKeyboardButton("✏️ Ввести дату вручную", callback_data="logs|input|0"))
    kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
    txt = "📂 <b>Просмотр логов</b>\nВыберите дату:"
    if msg_id:
        try:
            bot.edit_message_text(txt, chat_id, msg_id, reply_markup=kb)
            return
        except Exception:
            pass
    bot.send_message(chat_id, txt, reply_markup=kb)


def _send_logs_page(chat_id, date_str, page, edit_msg=None):
    try:
        dt       = datetime.strptime(date_str, "%d.%m.%Y")
        iso_date = dt.strftime("%Y-%m-%d")
    except ValueError:
        txt = "❌ Неверный формат даты. Используй: <code>ДД.ММ.ГГГГ</code>"
        return bot.send_message(chat_id, txt)

    if not os.path.exists(LOG_FILE):
        return bot.send_message(chat_id, "📭 Файл лога не найден.")

    with open(LOG_FILE, "r", encoding="utf-8") as fh:
        all_lines = fh.readlines()

    filtered    = [ln for ln in all_lines if ln.startswith("[" + iso_date)]
    total       = len(filtered)
    if total == 0:
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🗓 Другая дата", callback_data="logs|pick|0"))
        kb.add(types.InlineKeyboardButton("◀️ Меню", callback_data="menu:back"))
        txt = "📭 Логов за <b>" + date_str + "</b> не найдено."
        if edit_msg:
            bot.edit_message_text(txt, chat_id, edit_msg, reply_markup=kb)
        else:
            bot.send_message(chat_id, txt, reply_markup=kb)
        return

    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page        = max(1, min(page, total_pages))
    chunk       = filtered[(page-1)*PAGE_SIZE : page*PAGE_SIZE]

    header = ("<b>📋 Логи за " + date_str + "</b>"
              " | стр. " + str(page) + "/" + str(total_pages) +
              " | записей: " + str(total) + "\n\n")
    body   = "".join(chunk)
    text   = header + "<pre>" + body + "</pre>"

    kb = types.InlineKeyboardMarkup()
    nav = []
    if page > 1:
        nav.append(types.InlineKeyboardButton("◀️ " + str(page-1), callback_data="logs|" + date_str + "|" + str(page-1)))
    if page < total_pages:
        nav.append(types.InlineKeyboardButton(str(page+1) + " ▶️", callback_data="logs|" + date_str + "|" + str(page+1)))
    if nav: kb.row(*nav)
    kb.row(
        types.InlineKeyboardButton("🗓 Другая дата", callback_data="logs|pick|0"),
        types.InlineKeyboardButton("◀️ Меню",        callback_data="menu:back"),
    )

    if edit_msg:
        try:
            bot.edit_message_text(text, chat_id, edit_msg, reply_markup=kb)
            return
        except Exception:
            pass
    bot.send_message(chat_id, text, reply_markup=kb)


@bot.callback_query_handler(func=lambda c: c.data.startswith("logs|"))
def logs_callback(c: types.CallbackQuery):
    user = c.from_user
    bot.answer_callback_query(c.id)
    if not is_admin(user): return

    parts    = c.data.split("|")
    date_str = parts[1] if len(parts) > 1 else ""
    page     = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1

    if date_str in ("input", "pick"):
        PENDING[user.id] = {"action": "logs_date"}
        try:
            bot.edit_message_text(
                "✏️ Введите дату в формате <code>ДД.ММ.ГГГГ</code>:",
                c.message.chat.id, c.message.message_id,
                reply_markup=types.InlineKeyboardMarkup())
        except Exception:
            pass
        bot.send_message(c.message.chat.id, "Введите дату:",
                         reply_markup=types.ForceReply(selective=False))
        return

    _send_logs_page(c.message.chat.id, date_str, page, edit_msg=c.message.message_id)

# ─── ЗАПУСК ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    log.info("Бот запущен.")
    bot.infinity_polling(timeout=30, long_polling_timeout=30)