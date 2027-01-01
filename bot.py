import asyncio
import email as email_lib
from email.header import decode_header
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
import html
import imaplib
import json
import os
import re
from decimal import Decimal
import httpx
import psycopg
from google import genai
from google.genai import types
from playwright.async_api import async_playwright
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)
from netflix_validator import check_netflix_credentials

BOT_TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
ADMIN_CHAT_ID = int(os.environ["ADMIN_CHAT_ID"])
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "YourAdminUsername").lstrip("@")
ASSISTANT_USERNAME = os.environ.get("ASSISTANT_USERNAME", "Sarpanchh18").lstrip("@").lower()
ASSISTANT_CHAT_ID_ENV = os.environ.get("ASSISTANT_CHAT_ID", "").strip()
DEFAULT_CHANNEL_URL = os.environ.get("CHANNEL_URL", "https://t.me/your_channel")
TOS_URL = os.environ.get("TOS_URL", "https://example.com/tos")
BEP20_WALLET = os.environ.get("BEP20_WALLET", "0xYourBEP20WalletAddressHere").lower()
QRIS_IMAGE_URL = os.environ.get("QRIS_IMAGE_URL", "")
BSC_RPC_URL = os.environ.get("BSC_RPC_URL", "https://bsc-dataseed.binance.org/")

# Gemini AI Settings for QRIS Screenshot Validation
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

# Pay Later & Stock Alert Settings
PAYLATER_DAYS = int(os.environ.get("PAYLATER_DAYS", "3"))
LOW_STOCK_THRESHOLD = int(os.environ.get("LOW_STOCK_THRESHOLD", "3"))

# IMAP Settings for Gmail (use a Google App Password, not your main password)
IMAP_HOST = os.environ.get("IMAP_HOST", "imap.gmail.com").strip()
IMAP_EMAIL = os.environ.get("IMAP_EMAIL", "").strip()
IMAP_APP_PASSWORD = os.environ.get("IMAP_APP_PASSWORD", "").strip()

# Proxy Settings for Playwright reset flow
PROXY_SERVER = os.environ.get("PROXY_SERVER", "").strip()
PROXY_USERNAME = os.environ.get("PROXY_USERNAME", "").strip()
PROXY_PASSWORD = os.environ.get("PROXY_PASSWORD", "").strip()

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
KNOWN_TOKENS = {
    "0x55d398326f99059ff775485246999027b3197955": ("USDT", 18, True),
    "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d": ("USDC", 18, True),
}

VALID_NETFLIX_SENDERS = {
    "info@members.netflix.com",
    "info@account.netflix.com",
}
INVALID_NETFLIX_SENDERS = {
    "info@join.netflix.com",
}

(
    WAITING_DEPOSIT_TX,
    WAITING_BULK_ACCOUNTS,
    WAITING_MAIL_LOOKUP,
    WAITING_ADD_SERVICE,
    WAITING_ADD_STOCK_TYPE,
    WAITING_ADD_COUNTRY,
    WAITING_SINGLE_ACCOUNT,
    WAITING_REPORT_SS,
    WAITING_BULK_RESET,
    WAITING_BULK_CHANGEPASS_PW,
    WAITING_BULK_CHANGEPASS_LIST,
    WAITING_QRIS_PHOTO,
    WAITING_QRIS_SS,
    WAITING_PAYLATER_TX,
) = range(1, 15)

EMOJI_SETTING_KEYS = [
    "emoji_shop",      # 1
    "emoji_profile",   # 2
    "emoji_deposit",   # 3
    "emoji_support",   # 4
    "emoji_netflix",   # 5
    "emoji_channel",   # 6
    "emoji_wave",      # 7
    "emoji_wallet",    # 8
    "emoji_check",     # 9
    "emoji_warn",      # 10
    "emoji_mail",      # 11
    "emoji_lock",      # 12
    "emoji_key",       # 13
    "emoji_house",     # 14
    "emoji_box",       # 15
    "emoji_report",    # 16
    "emoji_globe",     # 17
    "emoji_refresh",   # 18
    "emoji_cross",     # 19
    "emoji_back",      # 20
    "emoji_paylater",  # 21
    "emoji_qris",      # 22
    "emoji_disney",    # 23
    "emoji_ai",        # 24
    "emoji_fire",      # 25
]

EMOJI_FALLBACKS = {
    "emoji_shop": "🛍",
    "emoji_profile": "👤",
    "emoji_deposit": "💰",
    "emoji_support": "🆘",
    "emoji_netflix": "🎬",
    "emoji_channel": "📣",
    "emoji_wave": "👋",
    "emoji_wallet": "💳",
    "emoji_check": "✅",
    "emoji_warn": "⚠️",
    "emoji_mail": "📧",
    "emoji_lock": "🔐",
    "emoji_key": "🔑",
    "emoji_house": "🏠",
    "emoji_box": "📦",
    "emoji_report": "🚨",
    "emoji_globe": "🌍",
    "emoji_refresh": "🔄",
    "emoji_cross": "❌",
    "emoji_back": "⬅️",
    "emoji_paylater": "🕒",
    "emoji_qris": "🇮🇩",
    "emoji_disney": "✨",
    "emoji_ai": "🤖",
    "emoji_fire": "🔥",
}


def init_db() -> None:
    with open("schema.sql", "r", encoding="utf-8") as f:
        sql = f.read()
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            cur.execute(
                """
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS paylater_allowed BOOLEAN NOT NULL DEFAULT FALSE
                """
            )
            cur.execute(
                """
                ALTER TABLE users
                ADD COLUMN IF NOT EXISTS is_banned BOOLEAN NOT NULL DEFAULT FALSE
                """
            )
            cur.execute(
                """
                ALTER TABLE netflix_accounts
                ADD COLUMN IF NOT EXISTS access_expires_at TIMESTAMPTZ
                """
            )
            cur.execute(
                """
                ALTER TABLE netflix_accounts
                ADD COLUMN IF NOT EXISTS stock_type TEXT NOT NULL DEFAULT 'new'
                """
            )
            cur.execute(
                """
                ALTER TABLE netflix_accounts
                ADD COLUMN IF NOT EXISTS country TEXT NOT NULL DEFAULT 'indo'
                """
            )
            cur.execute(
                """
                ALTER TABLE netflix_accounts
                ADD COLUMN IF NOT EXISTS service TEXT NOT NULL DEFAULT 'netflix'
                """
            )
            cur.execute(
                """
                ALTER TABLE netflix_accounts
                ADD COLUMN IF NOT EXISTS renewal_reminded BOOLEAN NOT NULL DEFAULT FALSE
                """
            )
            cur.execute(
                """
                UPDATE netflix_accounts
                SET access_expires_at = COALESCE(sold_at, NOW()) + INTERVAL '30 days'
                WHERE status = 'sold' AND access_expires_at IS NULL
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS replacement_requests (
                    id SERIAL PRIMARY KEY,
                    buyer_telegram_id BIGINT NOT NULL,
                    account_id INTEGER NOT NULL,
                    account_email TEXT NOT NULL,
                    screenshot_file_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    chosen_country TEXT,
                    replacement_account_id INTEGER,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS paylater_orders (
                    id SERIAL PRIMARY KEY,
                    telegram_id BIGINT NOT NULL,
                    product_name TEXT NOT NULL,
                    service TEXT NOT NULL,
                    country TEXT NOT NULL DEFAULT 'indo',
                    account_id INTEGER,
                    amount_usd NUMERIC(10, 4) NOT NULL,
                    due_at TIMESTAMPTZ NOT NULL,
                    status TEXT NOT NULL DEFAULT 'unpaid',
                    payment_method TEXT,
                    payment_proof TEXT,
                    ai_verdict TEXT,
                    reminder_stage INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    paid_at TIMESTAMPTZ
                )
                """
            )
            cur.execute(
                """
                ALTER TABLE paylater_orders
                ADD COLUMN IF NOT EXISTS reminder_stage INTEGER NOT NULL DEFAULT 0
                """
            )
            cur.execute(
                """
                INSERT INTO bot_settings (key, value)
                VALUES ('channel_url', %s)
                ON CONFLICT (key) DO NOTHING
                """,
                (DEFAULT_CHANNEL_URL,),
            )
            cur.execute(
                """
                INSERT INTO bot_settings (key, value)
                VALUES ('disney_price_usd', '4.00')
                ON CONFLICT (key) DO NOTHING
                """
            )
        conn.commit()


def is_admin(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id == ADMIN_CHAT_ID)


def get_assistant_chat_id() -> int:
    if ASSISTANT_CHAT_ID_ENV.isdigit():
        return int(ASSISTANT_CHAT_ID_ENV)
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT telegram_id FROM users WHERE LOWER(username) = %s LIMIT 1",
                (ASSISTANT_USERNAME,),
            )
            row = cur.fetchone()
            if row:
                return int(row[0])
    return ADMIN_CHAT_ID


def is_assistant_or_admin(user) -> bool:
    if not user:
        return False
    if user.id == ADMIN_CHAT_ID:
        return True
    if ASSISTANT_CHAT_ID_ENV.isdigit() and user.id == int(ASSISTANT_CHAT_ID_ENV):
        return True
    if user.username and user.username.lstrip("@").lower() == ASSISTANT_USERNAME:
        return True
    return False


def is_user_banned(telegram_id: int) -> bool:
    if telegram_id == ADMIN_CHAT_ID:
        return False
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT is_banned FROM users WHERE telegram_id = %s", (telegram_id,))
            row = cur.fetchone()
            return bool(row and row[0])


def can_use_paylater(telegram_id: int) -> bool:
    if telegram_id == ADMIN_CHAT_ID:
        return True
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT paylater_allowed, is_banned FROM users WHERE telegram_id = %s",
                (telegram_id,),
            )
            u = cur.fetchone()
            if u and u[1]:
                return False
            if u and u[0]:
                return True
            cur.execute(
                "SELECT 1 FROM orders WHERE telegram_id = %s AND status = 'fulfilled' LIMIT 1",
                (telegram_id,),
            )
            return cur.fetchone() is not None


def get_setting(key: str, default: str) -> str:
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM bot_settings WHERE key = %s", (key,))
            row = cur.fetchone()
            return row[0] if row else default


def set_setting(key: str, value: str) -> None:
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO bot_settings (key, value, updated_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
                """,
                (key, value),
            )
        conn.commit()


def get_emoji_id(key: str) -> str:
    return get_setting(key, "").strip()


def em(key: str) -> str:
    fallback = EMOJI_FALLBACKS.get(key, "")
    eid = get_emoji_id(key)
    if eid:
        return f'<tg-emoji emoji-id="{html.escape(eid)}">{fallback}</tg-emoji>'
    return fallback


def styled_btn(
    text: str,
    *,
    callback_data: str | None = None,
    url: str | None = None,
    style: str | None = None,
    emoji_key: str = "",
) -> InlineKeyboardButton:
    icon_emoji_id = get_emoji_id(emoji_key) if emoji_key else ""
    fallback = EMOJI_FALLBACKS.get(emoji_key, "") if emoji_key else ""
    label = text if icon_emoji_id or not fallback else f"{fallback} {text}"

    extra: dict[str, str] = {}
    if style:
        extra["style"] = style
    if icon_emoji_id:
        extra["icon_custom_emoji_id"] = icon_emoji_id

    kwargs: dict = {"text": label}
    if callback_data:
        kwargs["callback_data"] = callback_data
    if url:
        kwargs["url"] = url
    if extra:
        kwargs["api_kwargs"] = extra
    return InlineKeyboardButton(**kwargs)


def country_label(code: str) -> str:
    if code == "global":
        return "🌐 Global"
    return "🇮🇩 Indonesia" if code == "indo" else "🇲🇾 Malaysia"


def service_label(service: str) -> str:
    return "Disney+" if service == "disney" else "Netflix"


def parse_detected_country(reason: str) -> str:
    if "| COUNTRY:" in (reason or ""):
        return reason.split("| COUNTRY:", 1)[1].strip()
    return "Unknown"


def get_account_price_usd() -> Decimal:
    return Decimal(get_setting("account_price_usd", "5.00"))


def set_account_price_usd(price: Decimal) -> None:
    set_setting("account_price_usd", str(price))


def get_disney_price_usd() -> Decimal:
    return Decimal(get_setting("disney_price_usd", "4.00"))


def set_disney_price_usd(price: Decimal) -> None:
    set_setting("disney_price_usd", str(price))


def get_channel_url() -> str:
    return get_setting("channel_url", DEFAULT_CHANNEL_URL)


def set_channel_url(url: str) -> None:
    set_setting("channel_url", url)


def ensure_user(user) -> Decimal:
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (telegram_id, username, full_name)
                VALUES (%s, %s, %s)
                ON CONFLICT (telegram_id) DO UPDATE
                SET username = EXCLUDED.username, full_name = EXCLUDED.full_name
                """,
                (user.id, user.username, user.full_name),
            )
            cur.execute("SELECT balance_usd FROM users WHERE telegram_id = %s", (user.id,))
            bal = Decimal(str(cur.fetchone()[0]))
        conn.commit()
    return bal


def get_balance(telegram_id: int) -> Decimal:
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT balance_usd FROM users WHERE telegram_id = %s", (telegram_id,))
            row = cur.fetchone()
            return Decimal(str(row[0])) if row else Decimal("0")


async def check_and_alert_low_stock(
    context: ContextTypes.DEFAULT_TYPE, service: str, stock_type: str, country: str
) -> None:
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            if service == "disney":
                cur.execute(
                    "SELECT COUNT(*) FROM netflix_accounts WHERE status = 'available' AND service = 'disney' AND stock_type = 'new'"
                )
            else:
                cur.execute(
                    """
                    SELECT COUNT(*) FROM netflix_accounts
                    WHERE status = 'available' AND service = %s AND stock_type = %s AND country = %s
                    """,
                    (service, stock_type, country),
                )
            remaining = cur.fetchone()[0]

    if remaining <= LOW_STOCK_THRESHOLD:
        try:
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"{em('emoji_warn')} <b>Low Stock Alert!</b>\n"
                    f"Pool: <b>{service_label(service).upper()} / {stock_type.upper()} / {country_label(country)}</b>\n"
                    f"Remaining: <b>{remaining}</b> account(s)"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


def add_single_account(
    email: str,
    password: str = "",
    stock_type: str = "new",
    country: str = "indo",
    service: str = "netflix",
) -> tuple[bool, str]:
    email = email.strip().lower()
    password = (password or "").strip()
    if "@" not in email:
        return False, f"Invalid email: <code>{html.escape(email)}</code>"
    try:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO netflix_accounts (email, password, status, stock_type, country, service)
                    VALUES (%s, %s, 'available', %s, %s, %s)
                    ON CONFLICT (email) DO NOTHING
                    RETURNING id
                    """,
                    (email, password, stock_type, country, service),
                )
                inserted = cur.fetchone()
            conn.commit()
        if not inserted:
            return False, f"Already in DB: <code>{html.escape(email)}</code>"
        return True, (
            f"Added [{service_label(service).upper()} / {stock_type.upper()} / "
            f"{country_label(country)}] <code>{html.escape(email)}</code>"
        )
    except Exception as e:
        return False, f"DB error for <code>{html.escape(email)}</code>: {html.escape(str(e))}"


# --- AI SCREENSHOT VALIDATION ---

async def validate_qris_screenshot_ai(
    image_bytes: bytes, expected_qris: str, expected_usd: Decimal | None = None
) -> dict:
    if not GEMINI_API_KEY:
        return {
            "valid": False,
            "confidence": "low",
            "merchant": "unknown",
            "amount_idr": "unknown",
            "reason": "GEMINI_API_KEY not configured",
        }

    usd_hint = f" (expected value ~${expected_usd:.2f} USD in IDR)" if expected_usd else ""
    prompt = (
        f"You are verifying an Indonesian QRIS payment screenshot for merchant '{expected_qris.upper()}'{usd_hint}.\n"
        "Check if this is a genuine, COMPLETED/SUCCESSFUL QRIS payment receipt (e.g., Dana, OVO, GoPay, "
        "ShopeePay, SeaBank, BCA, Mandiri, BRI, BNI, etc.).\n"
        "Look for:\n"
        "1. Payment status clearly successful/berhasil (not pending/failed/cancelled).\n"
        "2. Merchant/recipient name matching or containing the expected merchant if visible.\n"
        "3. Obvious signs of tampering, mismatched fonts, or non-receipt images.\n\n"
        'Return ONLY valid JSON: {"valid": true/false, "confidence": "high/medium/low", '
        '"merchant": "detected name or unknown", "amount_idr": "detected amount or unknown", '
        '"reason": "short 1-sentence explanation"}'
    )

    def _call_ai() -> str:
        with genai.Client(api_key=GEMINI_API_KEY) as client:
            resp = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[
                    prompt,
                    types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"),
                ],
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    response_mime_type="application/json",
                ),
            )
            return (resp.text or "").strip()

    try:
        raw = await asyncio.wait_for(asyncio.to_thread(_call_ai), timeout=25.0)
        return json.loads(raw)
    except Exception as exc:
        return {
            "valid": False,
            "confidence": "low",
            "merchant": "unknown",
            "amount_idr": "unknown",
            "reason": f"AI error: {exc}",
        }


# --- IMAP HELPERS ---

def _decode_mime_header(value: str) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for part, charset in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(part)
    return "".join(decoded)


def _extract_email_parts(msg) -> tuple[str, str]:
    text_parts = []
    html_parts = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if ctype == "text/plain":
                text_parts.append(decoded)
            elif ctype == "text/html":
                html_parts.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="replace")
            if msg.get_content_type() == "text/html":
                html_parts.append(decoded)
            else:
                text_parts.append(decoded)
    return "\n".join(text_parts), "\n".join(html_parts)


def _html_to_clean_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    cleaned = re.sub(r"<(style|script|head)\b[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<!--.*?-->", " ", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return " ".join(cleaned.split())


def _extract_sender_addr(from_header: str) -> str:
    decoded = _decode_mime_header(from_header or "").lower()
    match = re.search(r"<([^>]+)>", decoded)
    return (match.group(1) if match else decoded).strip()


def check_netflix_imap_status_sync(target_email: str, lookback_msgs: int = 50) -> tuple[str, str]:
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return "unknown", "IMAP not configured"

    target_lower = target_email.strip().lower()
    mail = imaplib.IMAP4_SSL(IMAP_HOST, 993)
    try:
        mail.login(IMAP_EMAIL, IMAP_APP_PASSWORD)
        status, _ = mail.select('"[Gmail]/All Mail"', readonly=True)
        if status != "OK":
            status, _ = mail.select("INBOX", readonly=True)
        if status != "OK":
            return "unknown", "Inbox unavailable"

        status, data = mail.search(None, "TEXT", f'"{target_lower}"')
        if status != "OK" or not data or not data[0]:
            return "unknown", "No matching message found in IMAP"

        msg_ids = data[0].split()
        last_two = list(reversed(msg_ids[-2:]))
        seen = []

        for msg_id in last_two:
            ok, msg_data = mail.fetch(msg_id, "(RFC822)")
            if ok != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            msg = email_lib.message_from_bytes(msg_data[0][1])
            sender = _extract_sender_addr(msg.get("From", ""))
            seen.append(sender or "unknown")
            if sender in VALID_NETFLIX_SENDERS:
                return "valid", f"Matched From: {sender}"
            if sender in INVALID_NETFLIX_SENDERS:
                return "invalid", f"Matched From: {sender}"

        return "unknown", f"Last 2 messages From: {', '.join(seen) or 'unknown'}"
    finally:
        try:
            mail.logout()
        except Exception:
            pass


def _extract_otp_code(plain_text: str, is_disney: bool) -> str | None:
    text = re.sub(r"https?://\S+", " ", plain_text)
    text = re.sub(r"#[0-9a-fA-F]{3,8}\b", " ", text)
    text = re.sub(r"(?:©|copyright)\s*20\d{2}", " ", text, flags=re.IGNORECASE)

    def _is_valid_code(c: str) -> bool:
        if len(c) == 4 and 2020 <= int(c) <= 2035:
            return False
        return True

    if is_disney:
        patterns = [
            r"(?:passcode|one-time|verification|security|enter this|use this|code)[^0-9]{0,80}\b(\d{6})\b",
            r"\b(\d{6})\b",
        ]
    else:
        patterns = [
            r"(?:code|sign-in|sign in|verify|verification|passcode|one-time)[^0-9]{0,80}\b(\d{4,6})\b",
            r"\b(\d{4})\b",
            r"\b(\d{6})\b",
        ]

    for pat in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            candidate = m.group(1)
            if _is_valid_code(candidate):
                return candidate
    return None


def fetch_netflix_mail_sync(target_email: str, max_age_minutes: int = 20) -> tuple[bool, str, str]:
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return False, "Not Configured", f"{em('emoji_warn')} IMAP is not configured by the admin yet."

    target_lower = target_email.strip().lower()
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)

    try:
        mail = imaplib.IMAP4_SSL(IMAP_HOST, 993)
        mail.login(IMAP_EMAIL, IMAP_APP_PASSWORD)

        status, select_data = mail.select("INBOX", readonly=True)
        if status != "OK" or not select_data or not select_data[0]:
            mail.logout()
            return False, "Empty Inbox", "No recent emails found."

        total_msgs = int(select_data[0])
        if total_msgs <= 0:
            mail.logout()
            return False, "Empty Inbox", "No recent emails found."

        start_id = max(1, total_msgs - 24)
        msg_ids = [str(i).encode() for i in range(start_id, total_msgs + 1)]

        for msg_id in reversed(msg_ids):
            status, msg_data = mail.fetch(msg_id, "(RFC822)")
            if status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue

            msg = email_lib.message_from_bytes(msg_data[0][1])

            date_hdr = msg.get("Date")
            if date_hdr:
                try:
                    msg_dt = parsedate_to_datetime(date_hdr)
                    if msg_dt.tzinfo is None:
                        msg_dt = msg_dt.replace(tzinfo=timezone.utc)
                    if msg_dt < cutoff:
                        continue
                except Exception:
                    pass

            from_hdr = _decode_mime_header(msg.get("From", "")).lower()
            subject = _decode_mime_header(msg.get("Subject", ""))
            subject_lower = subject.lower()

            recipients = " ".join(
                filter(
                    None,
                    [
                        msg.get("To", ""),
                        msg.get("Delivered-To", ""),
                        msg.get("X-Original-To", ""),
                        msg.get("X-Forwarded-To", ""),
                        msg.get("Cc", ""),
                    ],
                )
            ).lower()

            raw_text, raw_html = _extract_email_parts(msg)
            combined_raw = raw_text + "\n" + raw_html
            combined_lower = combined_raw.lower()

            is_netflix = ("netflix" in from_hdr) or ("netflix" in subject_lower) or ("netflix.com" in combined_lower)
            is_disney = (
                ("disney" in from_hdr)
                or ("disneyplus" in from_hdr)
                or ("disney" in subject_lower)
                or ("disneyplus.com" in combined_lower)
            )
            if not (is_netflix or is_disney):
                continue
            if target_lower not in recipients and target_lower not in combined_lower:
                continue

            disney_only = is_disney and not is_netflix
            brand = "Disney+" if disney_only else "Netflix"

            clean_plain = " ".join(raw_text.split()) if raw_text.strip() else _html_to_clean_text(raw_html)
            if not clean_plain:
                clean_plain = _html_to_clean_text(combined_raw)

            hh_match = re.search(
                r"https://www\.netflix\.com/(?:account/travel/verify|account/update-primary-location|household)[^\s\"'<>]+",
                combined_raw,
                re.IGNORECASE,
            )
            if hh_match:
                clean_link = html.unescape(hh_match.group(0))
                mail.logout()
                return True, "Household / Travel Link", (
                    f"{em('emoji_house')} <b>Netflix Household / Access Link</b>\n"
                    f"{em('emoji_mail')} Account: <code>{html.escape(target_email)}</code>\n"
                    f"<i>Subject: {html.escape(subject)}</i>\n\n"
                    f'<a href="{html.escape(clean_link, quote=True)}">Tap here to approve / get code</a>'
                )

            reset_match = re.search(
                r"https://(?:www\.)?(?:netflix|disneyplus)\.com/(?:password|LoginHelp|identity/reset-password)[^\s\"'<>]+",
                combined_raw,
                re.IGNORECASE,
            )
            if reset_match or "reset" in subject_lower or "password" in subject_lower:
                if reset_match:
                    clean_link = html.unescape(reset_match.group(0))
                    mail.logout()
                    return True, f"{brand} Password Reset Link", (
                        f"{em('emoji_key')} <b>{brand} Password Reset Link</b>\n"
                        f"{em('emoji_mail')} Account: <code>{html.escape(target_email)}</code>\n"
                        f"<i>Subject: {html.escape(subject)}</i>\n\n"
                        f'<a href="{html.escape(clean_link, quote=True)}">Tap here to reset password</a>'
                    )

            code = _extract_otp_code(clean_plain, is_disney=disney_only)
            if not code and raw_html:
                code = _extract_otp_code(_html_to_clean_text(raw_html), is_disney=disney_only)

            if code:
                mail.logout()
                return True, f"{brand} Sign-In / Verification Code", (
                    f"{em('emoji_lock')} <b>{brand} Sign-In / Verification Code</b>\n"
                    f"{em('emoji_mail')} Account: <code>{html.escape(target_email)}</code>\n"
                    f"<i>Subject: {html.escape(subject)}</i>\n\n"
                    f"Code: <code>{code}</code>"
                )

        mail.logout()
        return False, "Not Found", (
            f"{em('emoji_warn')} No recent Netflix or Disney+ code/link found for <code>{html.escape(target_email)}</code> "
            f"in the last {max_age_minutes} minutes.\n\n"
            "Request the code/link on the app, wait 10–15 seconds, and try again."
        )
    except Exception as e:
        return False, "IMAP Error", f"{em('emoji_warn')} IMAP check failed: {html.escape(str(e))}"


def fetch_reset_link_sync(target_email: str, max_age_minutes: int = 30) -> tuple[bool, str]:
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return False, "IMAP is not configured."

    target_lower = target_email.strip().lower()
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)

    try:
        mail = imaplib.IMAP4_SSL(IMAP_HOST, 993)
        mail.login(IMAP_EMAIL, IMAP_APP_PASSWORD)
        status, select_data = mail.select("INBOX", readonly=True)
        if status != "OK" or not select_data or not select_data[0]:
            mail.logout()
            return False, "Inbox empty."

        total_msgs = int(select_data[0])
        start_id = max(1, total_msgs - 29)
        msg_ids = [str(i).encode() for i in range(start_id, total_msgs + 1)]

        for msg_id in reversed(msg_ids):
            status, msg_data = mail.fetch(msg_id, "(RFC822)")
            if status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            msg = email_lib.message_from_bytes(msg_data[0][1])

            date_hdr = msg.get("Date")
            if date_hdr:
                try:
                    msg_dt = parsedate_to_datetime(date_hdr)
                    if msg_dt.tzinfo is None:
                        msg_dt = msg_dt.replace(tzinfo=timezone.utc)
                    if msg_dt < cutoff:
                        continue
                except Exception:
                    pass

            recipients = " ".join(
                filter(
                    None,
                    [
                        msg.get("To", ""),
                        msg.get("Delivered-To", ""),
                        msg.get("X-Original-To", ""),
                        msg.get("X-Forwarded-To", ""),
                        msg.get("Cc", ""),
                    ],
                )
            ).lower()

            raw_text, raw_html = _extract_email_parts(msg)
            combined = raw_text + "\n" + raw_html
            if target_lower not in recipients and target_lower not in combined.lower():
                continue

            m = re.search(
                r"https://(?:www\.)?netflix\.com/password\?[^\s\"'<>]+",
                combined,
                re.IGNORECASE,
            )
            if not m:
                m = re.search(
                    r"https://(?:www\.)?disneyplus\.com/identity/reset-password[^\s\"'<>]+",
                    combined,
                    re.IGNORECASE,
                )
            if m:
                clean_url = html.unescape(m.group(0)).rstrip(").,]")
                mail.logout()
                return True, clean_url

        mail.logout()
        return False, f"No password reset link found for {target_email} in the last {max_age_minutes} minutes."
    except Exception as e:
        return False, f"IMAP error: {e}"


async def trigger_netflix_reset_sync(target_email: str, country_code: str) -> tuple[bool, str]:
    cc = country_code.strip().lower()
    if not cc or cc == "us":
        url = "https://www.netflix.com/loginhelp"
    elif cc in ("gb", "uk", "ca", "au", "nz", "ie"):
        url = f"https://www.netflix.com/{cc}/loginhelp"
    else:
        url = f"https://www.netflix.com/{cc}-en/loginhelp"

    launch_kwargs: dict = {"headless": True}
    if PROXY_SERVER:
        proxy_user = PROXY_USERNAME
        proxy_cc = "gb" if cc == "uk" else cc
        if proxy_cc and proxy_user and "__cr." not in proxy_user:
            proxy_user = f"{proxy_user}__cr.{proxy_cc}"
        proxy_cfg: dict = {"server": PROXY_SERVER}
        if proxy_user:
            proxy_cfg["username"] = proxy_user
        if PROXY_PASSWORD:
            proxy_cfg["password"] = PROXY_PASSWORD
        launch_kwargs["proxy"] = proxy_cfg

    async with async_playwright() as p:
        browser = await p.chromium.launch(**launch_kwargs)
        try:
            context = await browser.new_context(
                locale="en-US",
                extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)

            email_radio = page.locator('input[type="radio"][value="email"], label:has-text("Email")').first
            if await email_radio.count() > 0:
                try:
                    await email_radio.click(timeout=5000)
                except Exception:
                    pass

            email_input = page.locator(
                'input[name="forgot_password_input"], input[type="email"], input[autocomplete="email"], input[type="text"]'
            ).first
            await email_input.wait_for(state="visible", timeout=20000)
            await email_input.fill(target_email)

            submit_btn = page.locator(
                'button[data-uia="action_forgot_password"], '
                'button[data-uia*="forgot_password"], '
                'button:has-text("Email Me"), '
                'button:has-text("Send Email"), '
                'button[type="submit"], '
                'button[data-uia*="submit"], '
                '.forgot-password-action-button'
            ).first
            await submit_btn.wait_for(state="visible", timeout=20000)
            await submit_btn.click(timeout=20000)

            await page.wait_for_timeout(4500)
            body_text = (await page.inner_text("body")).lower()

            alert = page.locator('[data-uia*="alert"], .ui-message-contents, [role="alert"]').first
            if await alert.count() > 0:
                err_txt = (await alert.inner_text()).strip()
                if err_txt:
                    return False, f"Netflix message: {html.escape(err_txt)}"

            input_still_visible = await email_input.is_visible()
            if not input_still_visible or any(
                phrase in body_text
                for phrase in [
                    "email sent",
                    "we sent an email",
                    "an email with instructions on how to reset your password has been sent",
                    "e-mail enviado",
                    "enviamos um email",
                    "enviamos um e-mail",
                ]
            ):
                return True, f"Done! Reset email sent to <code>{html.escape(target_email)}</code> via <b>{cc.upper() or 'US'}</b> proxy."

            return False, "Clicked submit, but Netflix did not confirm 'Email Sent' (rate limit or captcha)."
        finally:
            await browser.close()


async def change_password_via_link_sync(
    reset_url: str, new_password: str, country_code: str = "US"
) -> tuple[bool, str]:
    cc = country_code.strip().lower()
    launch_kwargs: dict = {"headless": True}
    if PROXY_SERVER:
        proxy_user = PROXY_USERNAME
        proxy_cc = "gb" if cc == "uk" else cc
        if proxy_cc and proxy_user and "__cr." not in proxy_user:
            proxy_user = f"{proxy_user}__cr.{proxy_cc}"
        proxy_cfg: dict = {"server": PROXY_SERVER}
        if proxy_user:
            proxy_cfg["username"] = proxy_user
        if PROXY_PASSWORD:
            proxy_cfg["password"] = PROXY_PASSWORD
        launch_kwargs["proxy"] = proxy_cfg

    async with async_playwright() as p:
        browser = await p.chromium.launch(**launch_kwargs)
        try:
            context = await browser.new_context(
                locale="en-US",
                extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            page = await context.new_page()
            await page.goto(reset_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(2000)

            for cookie_sel in [
                'button:has-text("Accept")',
                'button:has-text("Accepter")',
                'button[data-uia="cookie-disclosure-button-accept"]',
            ]:
                btn = page.locator(cookie_sel).first
                if await btn.count() > 0:
                    try:
                        await btn.click(timeout=3000)
                        await page.wait_for_timeout(500)
                        break
                    except Exception:
                        pass

            pwd_input = page.locator(
                'input[name="newPassword"], '
                'input[data-uia="newPassword"], '
                'input[autocomplete="new-password"], '
                'input[type="password"]'
            ).first

            try:
                await pwd_input.wait_for(state="visible", timeout=20000)
            except Exception:
                snippet = " ".join((await page.inner_text("body")).split())[:200]
                return False, (
                    f"Password input not found.\n"
                    f"URL: <code>{html.escape(page.url[:120])}</code>\n"
                    f"Page: <code>{html.escape(snippet)}</code>"
                )

            await pwd_input.fill(new_password)

            all_pwds = page.locator('input[type="password"]')
            if await all_pwds.count() > 1:
                await all_pwds.nth(1).fill(new_password)

            save_btn = page.locator(
                'button[data-uia="btn-save"], '
                'button[data-uia*="save"], '
                'button[type="submit"], '
                'button:has-text("Save"), '
                'button:has-text("Enregistrer"), '
                'button:has-text("Submit")'
            ).first
            await save_btn.wait_for(state="visible", timeout=15000)
            await save_btn.click(timeout=15000)

            await page.wait_for_timeout(4500)
            body_text = (await page.inner_text("body")).lower()

            alert = page.locator('[data-uia*="alert"], .ui-message-contents, [role="alert"]').first
            if await alert.count() > 0:
                err_txt = (await alert.inner_text()).strip()
                if err_txt:
                    return False, f"Message: {html.escape(err_txt)}"

            if any(k in body_text for k in ["password has been changed", "password updated", "browse", "who's watching"]):
                return True, f"Password changed to <code>{html.escape(new_password)}</code>"

            if not await pwd_input.is_visible():
                return True, f"Password submitted (new password: <code>{html.escape(new_password)}</code>)"

            return False, "Submitted, but could not confirm password change (link expired or captcha)."
        finally:
            await browser.close()


def _parse_reset_line(line: str) -> tuple[str, str] | None:
    cleaned = line.strip()
    if not cleaned or cleaned.startswith("#"):
        return None
    if ":" in cleaned:
        email_part, cc_part = cleaned.split(":", 1)
        cc = cc_part.strip().upper() or "US"
    else:
        email_part, cc = cleaned, "US"
    target_email = email_part.strip().lower()
    if "@" not in target_email or " " in target_email:
        return None
    return target_email, cc


async def get_bnb_usd_price(client: httpx.AsyncClient) -> Decimal | None:
    try:
        resp = await client.get("https://api.binance.com/api/v3/ticker/price?symbol=BNBUSDT")
        data = resp.json()
        if "price" in data:
            return Decimal(data["price"])
    except Exception:
        pass
    return None


# --- KEYBOARDS & HOME ---

def home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [styled_btn("Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")],
        [
            styled_btn("Pay Later / Dues", callback_data="menu_paylater", style="primary", emoji_key="emoji_paylater"),
            styled_btn("Get Mail Code", callback_data="menu_mail_lookup", style="primary", emoji_key="emoji_mail"),
        ],
        [styled_btn("Report Account (Wiped/Hold)", callback_data="menu_report", style="danger", emoji_key="emoji_report")],
        [
            styled_btn("My Profile", callback_data="menu_profile", style="success", emoji_key="emoji_profile"),
            styled_btn("Deposit", callback_data="menu_deposit", style="success", emoji_key="emoji_deposit"),
        ],
        [styled_btn("Support", callback_data="menu_support", style="success", emoji_key="emoji_support")],
    ])


def back_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [styled_btn("Main Menu", callback_data="back_home", style="success", emoji_key="emoji_back")]
    ])


def build_home_text(user, balance: Decimal) -> str:
    name = html.escape(user.first_name or "there")
    channel_url = html.escape(get_channel_url(), quote=True)
    tos_url = html.escape(TOS_URL, quote=True)

    return (
        f"{em('emoji_fire')} <b>Welcome to the Account Shop</b>\n\n"
        f"{em('emoji_wave')} <b>Hey {name}</b>\n"
        "<i>Premium products. Fast delivery. Best prices.</i>\n\n"
        "<blockquote>"
        f"{em('emoji_shop')} <b>Shop:</b> Netflix (Indo / Malay) &amp; {em('emoji_disney')} Disney+\n"
        f"{em('emoji_paylater')} <b>Pay Later:</b> Get now, pay in {PAYLATER_DAYS} days via QRIS or Binance\n"
        f"{em('emoji_mail')} <b>Get Mail Code / HH:</b> just type your account email anytime!\n"
        f"{em('emoji_report')} <b>Report Account:</b> request replacement if wiped/hold\n"
        f"{em('emoji_deposit')} <b>Deposit:</b> add funds via BEP20 or QRIS\n"
        f"{em('emoji_profile')} <b>My Profile:</b> balance and orders"
        "</blockquote>\n\n"
        "<blockquote>"
        f'{em("emoji_channel")} <b>Channel:</b> <a href="{channel_url}">Join Channel</a>'
        "</blockquote>\n\n"
        f'Terms of Service: <a href="{tos_url}">Read here</a>\n\n'
        f"{em('emoji_netflix')} <b>Made By:</b> @mizu221\n"
        f"{em('emoji_wallet')} <b>Wallet Balance:</b> <code>${balance:.2f} USD</code>\n\n"
        "<i>Choose an option below or send your purchased email directly to get a code.</i>"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    balance = ensure_user(user)
    if is_user_banned(user.id):
        msg = f"{em('emoji_cross')} Your account is restricted. Contact @{html.escape(ADMIN_USERNAME)}."
        if update.message:
            await update.message.reply_text(msg, parse_mode="HTML")
        elif update.callback_query:
            await update.callback_query.answer("Restricted.", show_alert=True)
        return ConversationHandler.END

    text = build_home_text(user, balance)

    if update.message:
        await update.message.reply_text(
            text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=home_keyboard()
        )
    elif update.callback_query:
        await update.callback_query.answer()
        try:
            await update.callback_query.edit_message_text(
                text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=home_keyboard()
            )
        except Exception:
            await update.callback_query.message.reply_text(
                text, parse_mode="HTML", disable_web_page_preview=True, reply_markup=home_keyboard()
            )
    return ConversationHandler.END


# --- BACKGROUND JOB: PAY LATER REMINDERS, AUTO-REVOKE & 30-DAY RENEWAL ALERTS ---

async def check_paylater_dues(context: ContextTypes.DEFAULT_TYPE) -> None:
    now = datetime.now(timezone.utc)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            # 1) Revoke access for overdue unpaid Pay Later orders
            cur.execute(
                """
                SELECT p.id, p.telegram_id, p.account_id, p.amount_usd, a.email
                FROM paylater_orders p
                LEFT JOIN netflix_accounts a ON a.id = p.account_id
                WHERE p.status = 'unpaid' AND p.due_at <= NOW()
                """
            )
            overdue_rows = cur.fetchall()

            for order_id, buyer_id, acc_id, amount_usd, acc_email in overdue_rows:
                cur.execute(
                    "UPDATE paylater_orders SET status = 'overdue_revoked' WHERE id = %s",
                    (order_id,),
                )
                if acc_id:
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET access_expires_at = NOW()
                        WHERE id = %s AND sold_to_telegram_id = %s
                        """,
                        (acc_id, buyer_id),
                    )
                conn.commit()

                try:
                    await context.bot.send_message(
                        chat_id=buyer_id,
                        text=(
                            f"{em('emoji_cross')} <b>Access Removed — Pay Later Overdue</b>\n\n"
                            f"Order <b>#{order_id}</b> (<code>${Decimal(str(amount_usd)):.2f} USD</code>) is past due.\n"
                            f"{em('emoji_mail')} Account: <code>{html.escape(acc_email or 'N/A')}</code>\n\n"
                            f"{em('emoji_lock')} <b>Access has been removed.</b> Pay your due below via QRIS or Binance to regain access."
                        ),
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([
                            [styled_btn("Pay to Regain Access", callback_data="menu_paylater", style="danger", emoji_key="emoji_paylater")]
                        ]),
                    )
                except Exception:
                    pass

                try:
                    await context.bot.send_message(
                        chat_id=ADMIN_CHAT_ID,
                        text=(
                            f"{em('emoji_report')} <b>Pay Later Overdue (Access Removed)</b>\n"
                            f"Order #{order_id} | Buyer: <code>{buyer_id}</code>\n"
                            f"Account: <code>{html.escape(acc_email or 'N/A')}</code>\n"
                            f"Due: <code>${Decimal(str(amount_usd)):.2f} USD</code>"
                        ),
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([
                            [
                                styled_btn("Send Reset", callback_data=f"pl_reset_{order_id}", style="danger", emoji_key="emoji_key"),
                                styled_btn("Ban User", callback_data=f"pl_ban_{buyer_id}", style="danger", emoji_key="emoji_cross"),
                            ],
                            [
                                styled_btn("Mark Paid", callback_data=f"pl_approve_{order_id}", style="success", emoji_key="emoji_check"),
                                styled_btn("Extend +1d", callback_data=f"pl_extend_{order_id}", style="primary", emoji_key="emoji_paylater"),
                            ],
                        ]),
                    )
                except Exception:
                    pass

            # 2) Send 24h (stage 1) and 6h (stage 2) Pay Later reminders
            cur.execute(
                """
                SELECT p.id, p.telegram_id, p.amount_usd, p.due_at, p.reminder_stage, a.email
                FROM paylater_orders p
                LEFT JOIN netflix_accounts a ON a.id = p.account_id
                WHERE p.status = 'unpaid' AND p.due_at > NOW()
                """
            )
            upcoming_rows = cur.fetchall()

            for order_id, buyer_id, amount_usd, due_at, stage, acc_email in upcoming_rows:
                due_dt = due_at if due_at.tzinfo else due_at.replace(tzinfo=timezone.utc)
                hours_left = (due_dt - now).total_seconds() / 3600

                new_stage = None
                label = ""
                if hours_left <= 6 and stage < 2:
                    new_stage = 2
                    label = "Final Warning (Less than 6 hours left)"
                elif hours_left <= 24 and stage < 1:
                    new_stage = 1
                    label = "Payment Reminder (Less than 24 hours left)"

                if new_stage is None:
                    continue

                cur.execute(
                    "UPDATE paylater_orders SET reminder_stage = %s WHERE id = %s",
                    (new_stage, order_id),
                )
                conn.commit()

                try:
                    await context.bot.send_message(
                        chat_id=buyer_id,
                        text=(
                            f"{em('emoji_paylater')} <b>{label}</b>\n\n"
                            f"Order <b>#{order_id}</b> | Amount Due: <code>${Decimal(str(amount_usd)):.2f} USD</code>\n"
                            f"{em('emoji_mail')} Account: <code>{html.escape(acc_email or 'N/A')}</code>\n"
                            f"Due By: <b>{due_dt.strftime('%Y-%m-%d %H:%M UTC')}</b>\n\n"
                            "Pay via <b>QRIS</b> or <b>Binance (BEP20)</b> before the deadline, "
                            "or your access will be removed automatically."
                        ),
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([
                            [styled_btn("Pay Due Now", callback_data="menu_paylater", style="primary", emoji_key="emoji_deposit")]
                        ]),
                    )
                except Exception:
                    pass

            # 3) 30-day renewal reminder (~48h before expiry for paid accounts)
            cur.execute(
                """
                SELECT a.id, a.sold_to_telegram_id, a.email, a.access_expires_at
                FROM netflix_accounts a
                WHERE a.status = 'sold'
                  AND a.sold_to_telegram_id IS NOT NULL
                  AND a.renewal_reminded = FALSE
                  AND a.access_expires_at IS NOT NULL
                  AND a.access_expires_at > NOW()
                  AND a.access_expires_at <= NOW() + INTERVAL '48 hours'
                  AND NOT EXISTS (
                      SELECT 1 FROM paylater_orders p
                      WHERE p.account_id = a.id AND p.status IN ('unpaid', 'overdue_revoked', 'pending_review')
                  )
                """
            )
            expiring_rows = cur.fetchall()
            for acc_id, buyer_id, acc_email, exp_at in expiring_rows:
                cur.execute("UPDATE netflix_accounts SET renewal_reminded = TRUE WHERE id = %s", (acc_id,))
                conn.commit()
                try:
                    await context.bot.send_message(
                        chat_id=buyer_id,
                        text=(
                            f"{em('emoji_warn')} <b>30-Day Mail Access Expiring Soon</b>\n\n"
                            f"{em('emoji_mail')} Account: <code>{html.escape(acc_email)}</code>\n"
                            f"Expires: <b>{exp_at.strftime('%Y-%m-%d %H:%M UTC')}</b>\n\n"
                            f"Contact <b>@{html.escape(ADMIN_USERNAME)}</b> or top up your wallet to renew!"
                        ),
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([
                            [styled_btn("Go to Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")],
                            [styled_btn("Support", callback_data="menu_support", style="success", emoji_key="emoji_support")],
                        ]),
                    )
                except Exception:
                    pass


# --- PAY LATER MENU & CHECKOUT ---

async def menu_paylater(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    ensure_user(user)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.id, p.product_name, p.amount_usd, p.due_at, p.status, a.email
                FROM paylater_orders p
                LEFT JOIN netflix_accounts a ON a.id = p.account_id
                WHERE p.telegram_id = %s AND p.status IN ('unpaid', 'overdue_revoked', 'pending_review')
                ORDER BY p.id DESC
                LIMIT 1
                """,
                (user.id,),
            )
            active = cur.fetchone()

    if active:
        order_id, prod_name, amt, due_at, status, acc_email = active
        due_dt = due_at if due_at.tzinfo else due_at.replace(tzinfo=timezone.utc)
        status_label = {
            "unpaid": f"{em('emoji_warn')} Unpaid",
            "overdue_revoked": f"{em('emoji_cross')} Overdue (Access Removed)",
            "pending_review": f"{em('emoji_ai')} Screenshot Under Review",
        }.get(status, status)

        text = (
            f"{em('emoji_paylater')} <b>Your Active Pay Later Due</b>\n\n"
            "<blockquote>"
            f"• <b>Order:</b> #{order_id} ({html.escape(prod_name)})\n"
            f"• <b>Account:</b> <code>{html.escape(acc_email or 'N/A')}</code>\n"
            f"• <b>Amount Due:</b> <code>${Decimal(str(amt)):.2f} USD</code>\n"
            f"• <b>Due By:</b> <b>{due_dt.strftime('%Y-%m-%d %H:%M UTC')}</b>\n"
            f"• <b>Status:</b> {status_label}"
            "</blockquote>\n\n"
            "Choose a payment method below to settle your due (if access was removed, paying restores it immediately):"
        )
        kb = InlineKeyboardMarkup([
            [
                styled_btn("Avee QRIS", callback_data=f"pl_qris_{order_id}_avee", style="primary", emoji_key="emoji_qris"),
                styled_btn("Orla QRIS", callback_data=f"pl_qris_{order_id}_orla", style="primary", emoji_key="emoji_qris"),
            ],
            [styled_btn("Binance (BEP20 Auto)", callback_data=f"pl_bep20_{order_id}", style="success", emoji_key="emoji_wallet")],
            [styled_btn("Main Menu", callback_data="back_home", emoji_key="emoji_back")],
        ])
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
        return ConversationHandler.END

    if not can_use_paylater(user.id):
        await query.edit_message_text(
            f"{em('emoji_lock')} <b>Pay Later Locked</b>\n\n"
            "Pay Later is available for <b>repeat buyers</b> (at least 1 completed order) or admin-approved users.\n\n"
            f"Buy your first account via wallet deposit, or contact <b>@{html.escape(ADMIN_USERNAME)}</b> to request access.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Go to Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")],
                [styled_btn("Contact Admin", url=f"https://t.me/{ADMIN_USERNAME}", style="success", emoji_key="emoji_support")],
                [styled_btn("Main Menu", callback_data="back_home", emoji_key="emoji_back")],
            ]),
        )
        return ConversationHandler.END

    nf_price = get_account_price_usd()
    dp_price = get_disney_price_usd()
    text = (
        f"{em('emoji_paylater')} <b>Pay Later — Buy Now, Pay in {PAYLATER_DAYS} Days</b>\n\n"
        "<blockquote>"
        f"• <b>Window:</b> {PAYLATER_DAYS} days to pay via <b>QRIS (Avee/Orla)</b> or <b>Binance (BEP20)</b>\n"
        f"• <b>Reminders:</b> Automatic bot alerts at 24h &amp; 6h before due\n"
        f"• <b>Policy:</b> If unpaid after {PAYLATER_DAYS} days, access is automatically removed until paid"
        "</blockquote>\n\n"
        "Select a product to get on Pay Later:"
    )
    kb = InlineKeyboardMarkup([
        [
            styled_btn(f"🇮🇩 Netflix Indo (${nf_price:.2f})", callback_data="pl_buy_netflix_indo", style="primary", emoji_key="emoji_netflix"),
            styled_btn(f"🇲🇾 Netflix Malay (${nf_price:.2f})", callback_data="pl_buy_netflix_malay", style="primary", emoji_key="emoji_netflix"),
        ],
        [styled_btn(f"Disney+ (${dp_price:.2f})", callback_data="pl_buy_disney", style="primary", emoji_key="emoji_disney")],
        [styled_btn("Main Menu", callback_data="back_home", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
    return ConversationHandler.END


async def handle_paylater_buy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    ensure_user(user)

    if not can_use_paylater(user.id):
        await query.edit_message_text(
            f"{em('emoji_lock')} Pay Later is only available for repeat buyers or approved users.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
        return

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id FROM paylater_orders
                WHERE telegram_id = %s AND status IN ('unpaid', 'overdue_revoked', 'pending_review')
                LIMIT 1
                """,
                (user.id,),
            )
            if cur.fetchone():
                await query.edit_message_text(
                    f"{em('emoji_warn')} You already have an active Pay Later due. Please pay it first.",
                    parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup([
                        [styled_btn("View My Due", callback_data="menu_paylater", style="primary", emoji_key="emoji_paylater")]
                    ]),
                )
                return

    if query.data == "pl_buy_disney":
        service, country = "disney", "global"
        price = get_disney_price_usd()
        product_name = "Disney+ Monthly (Pay Later)"
    elif query.data == "pl_buy_netflix_malay":
        service, country = "netflix", "malay"
        price = get_account_price_usd()
        product_name = "Netflix Monthly MALAY (Pay Later)"
    else:
        service, country = "netflix", "indo"
        price = get_account_price_usd()
        product_name = "Netflix Monthly INDO (Pay Later)"

    status_msg = await query.edit_message_text(
        f"{em('emoji_refresh')} Preparing your <b>Pay Later</b> {service_label(service)} account...",
        parse_mode="HTML",
    )

    assigned = None
    if service == "disney":
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, email FROM netflix_accounts
                    WHERE status = 'available' AND service = 'disney' AND stock_type = 'new'
                    ORDER BY id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
                )
                row = cur.fetchone()
                if row:
                    acc_id, acc_email = row
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET status = 'sold',
                            sold_to_telegram_id = %s,
                            sold_at = NOW(),
                            access_expires_at = NOW() + (%s || ' days')::INTERVAL,
                            last_checked_at = NOW(),
                            last_error = NULL
                        WHERE id = %s
                        """,
                        (user.id, str(PAYLATER_DAYS), acc_id),
                    )
                    cur.execute(
                        """
                        INSERT INTO paylater_orders (telegram_id, product_name, service, country, account_id, amount_usd, due_at)
                        VALUES (%s, %s, %s, %s, %s, %s, NOW() + (%s || ' days')::INTERVAL)
                        RETURNING id, due_at
                        """,
                        (user.id, product_name, service, country, acc_id, price, str(PAYLATER_DAYS)),
                    )
                    pl_id, due_at = cur.fetchone()
                    conn.commit()
                    assigned = {
                        "id": acc_id,
                        "email": acc_email,
                        "password": "",
                        "pl_id": pl_id,
                        "due_at": due_at,
                        "acct_country": "Global",
                    }
    else:
        while True:
            with psycopg.connect(DATABASE_URL) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id, email, password FROM netflix_accounts
                        WHERE status = 'available' AND service = 'netflix' AND stock_type = 'new' AND country = %s
                        ORDER BY id ASC
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                        """,
                        (country,),
                    )
                    row = cur.fetchone()
                    if not row:
                        break
                    acc_id, acc_email, acc_pwd = row
                    cur.execute(
                        "UPDATE netflix_accounts SET status = 'checking', last_checked_at = NOW() WHERE id = %s",
                        (acc_id,),
                    )
                conn.commit()

            try:
                is_ok, reason = await asyncio.wait_for(check_netflix_credentials(acc_email, acc_pwd), timeout=35.0)
            except Exception as exc:
                is_ok, reason = False, f"Validation error: {exc}"

            with psycopg.connect(DATABASE_URL) as conn:
                with conn.cursor() as cur:
                    if is_ok:
                        cur.execute(
                            """
                            UPDATE netflix_accounts
                            SET status = 'sold',
                                sold_to_telegram_id = %s,
                                sold_at = NOW(),
                                access_expires_at = NOW() + (%s || ' days')::INTERVAL,
                                last_checked_at = NOW(),
                                last_error = NULL
                            WHERE id = %s
                            """,
                            (user.id, str(PAYLATER_DAYS), acc_id),
                        )
                        cur.execute(
                            """
                            INSERT INTO paylater_orders (telegram_id, product_name, service, country, account_id, amount_usd, due_at)
                            VALUES (%s, %s, %s, %s, %s, %s, NOW() + (%s || ' days')::INTERVAL)
                            RETURNING id, due_at
                            """,
                            (user.id, product_name, service, country, acc_id, price, str(PAYLATER_DAYS)),
                        )
                        pl_id, due_at = cur.fetchone()
                        conn.commit()
                        clean_pwd = (acc_pwd or "").split("|", 1)[0].strip()
                        assigned = {
                            "id": acc_id,
                            "email": acc_email,
                            "password": clean_pwd,
                            "pl_id": pl_id,
                            "due_at": due_at,
                            "acct_country": parse_detected_country(reason),
                        }
                        break
                    else:
                        cur.execute(
                            "UPDATE netflix_accounts SET status = 'invalid', last_error = %s, last_checked_at = NOW() WHERE id = %s",
                            (reason[:500], acc_id),
                        )
                        conn.commit()

    if not assigned:
        await status_msg.edit_text(
            f"{em('emoji_warn')} No valid <b>{service_label(service)} ({country_label(country)})</b> stock available right now.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
        return

    due_str = assigned["due_at"].strftime("%Y-%m-%d %H:%M UTC")
    pwd_line = (
        f"{em('emoji_key')} Password: <code>{html.escape(assigned['password'])}</code>\n"
        if assigned["password"]
        else f"{em('emoji_key')} Login / Reset: <i>Use email + code/reset link below</i>\n"
    )
    await status_msg.edit_text(
        f"{em('emoji_paylater')} <b>Pay Later Order #{assigned['pl_id']} Delivered!</b>\n\n"
        f"{em('emoji_globe')} Product: <b>{html.escape(product_name)}</b>\n"
        f"{em('emoji_globe')} Account Country: <b>{html.escape(assigned['acct_country'])}</b>\n"
        f"{em('emoji_mail')} Email: <code>{html.escape(assigned['email'])}</code>\n"
        f"{pwd_line}"
        f"{em('emoji_deposit')} Amount Due: <code>${price:.2f} USD</code>\n"
        f"{em('emoji_warn')} Due By: <b>{due_str}</b> ({PAYLATER_DAYS} days)\n\n"
        "<i>Type your email anytime in this chat to get codes. Pay before the due date or access will be removed.</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [styled_btn("Get Code / HH / Reset", callback_data=f"get_code_{assigned['id']}", style="primary", emoji_key="emoji_lock")],
            [styled_btn("Pay Due Now", callback_data="menu_paylater", style="success", emoji_key="emoji_paylater")],
            [styled_btn("Main Menu", callback_data="back_home", emoji_key="emoji_back")],
        ]),
    )
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            f"{em('emoji_paylater')} <b>New Pay Later Order #{assigned['pl_id']}</b>\n"
            f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
            f"Account: <code>{html.escape(assigned['email'])}</code> ({html.escape(assigned['acct_country'])})\n"
            f"Due: <code>${price:.2f} USD</code> by <b>{due_str}</b>"
        ),
        parse_mode="HTML",
    )
    await check_and_alert_low_stock(context, service, "new", country)


async def handle_paylater_qris_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    parts = query.data.split("_")
    order_id = int(parts[2])
    which = parts[3]

    context.user_data["qris_mode"] = "paylater"
    context.user_data["qris_order_id"] = order_id
    context.user_data["qris_merchant"] = which

    file_id = get_setting(f"qris_{which}_file_id", "").strip()
    caption = (
        f"{em('emoji_qris')} <b>Pay Later #{order_id} — {which.upper()} QRIS</b>\n\n"
        "1. Scan the QRIS code and complete your payment.\n"
        f"2. Send the <b>payment screenshot (photo)</b> right here.\n"
        f"{em('emoji_ai')} Our AI will verify your screenshot and notify admin."
    )
    kb = InlineKeyboardMarkup([
        [styled_btn("Cancel", callback_data="menu_paylater", style="danger", emoji_key="emoji_cross")]
    ])

    if file_id:
        await query.message.reply_photo(photo=file_id, caption=caption, parse_mode="HTML", reply_markup=kb)
    elif QRIS_IMAGE_URL:
        await query.message.reply_photo(photo=QRIS_IMAGE_URL, caption=caption, parse_mode="HTML", reply_markup=kb)
    else:
        await query.edit_message_text(
            caption + "\n\n<i>(Admin hasn't uploaded this QRIS photo yet via /setqris.)</i>",
            parse_mode="HTML",
            reply_markup=kb,
        )
    return WAITING_QRIS_SS


async def handle_paylater_bep20_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    order_id = int(query.data.split("_")[2])
    context.user_data["pl_bep20_order_id"] = order_id

    await query.edit_message_text(
        f"{em('emoji_wallet')} <b>Pay Later #{order_id} — Binance (BEP20)</b>\n\n"
        "Send <b>USDT / USDC / BNB (BEP20)</b> to:\n"
        f"<code>{BEP20_WALLET}</code>\n\n"
        f"{em('emoji_warn')} Use <b>BNB Smart Chain (BEP20)</b> only.\n"
        "Paste your <b>Transaction Hash (<code>0x...</code>)</b> here to settle automatically:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [styled_btn("Cancel", callback_data="menu_paylater", style="danger", emoji_key="emoji_cross")]
        ]),
    )
    return WAITING_PAYLATER_TX


async def receive_paylater_tx(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    tx_hash = update.message.text.strip()
    order_id = context.user_data.get("pl_bep20_order_id")
    if not order_id:
        await update.message.reply_text("Session expired. Tap Pay Later again.", reply_markup=home_keyboard())
        return ConversationHandler.END

    if not re.fullmatch(r"0x[a-fA-F0-9]{64}", tx_hash):
        await update.message.reply_text(
            f"{em('emoji_warn')} Invalid hash format. Send a 66-character <code>0x...</code> hash or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_PAYLATER_TX

    normalized_hash = tx_hash.lower()
    user = update.effective_user

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM deposits WHERE tx_ref = %s", (normalized_hash,))
            if cur.fetchone():
                await update.message.reply_text(f"{em('emoji_cross')} This transaction hash was already used.", parse_mode="HTML")
                return ConversationHandler.END
            cur.execute(
                "SELECT amount_usd, account_id FROM paylater_orders WHERE id = %s AND telegram_id = %s",
                (order_id, user.id),
            )
            row = cur.fetchone()
            if not row:
                await update.message.reply_text(f"{em('emoji_cross')} Pay Later order not found.", parse_mode="HTML")
                return ConversationHandler.END
            due_usd, acc_id = Decimal(str(row[0])), row[1]

    checking = await update.message.reply_text(
        f"{em('emoji_refresh')} Verifying BEP20 payment on BNB Smart Chain...",
        parse_mode="HTML",
    )
    ok, label, usd_amount = await inspect_bep20_deposit(normalized_hash)
    if not ok or usd_amount < due_usd:
        await checking.edit_text(
            f"{em('emoji_warn')} Payment not sufficient or not found.\n"
            f"Expected: <code>${due_usd:.2f} USD</code> | Found: <b>{html.escape(label)}</b>\n"
            "Send another hash or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_PAYLATER_TX

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO deposits (telegram_id, method, tx_ref, amount_usd) VALUES (%s, 'bep20_paylater', %s, %s)",
                (user.id, normalized_hash, usd_amount),
            )
            cur.execute(
                """
                UPDATE paylater_orders
                SET status = 'paid', payment_method = 'binance_bep20', payment_proof = %s, paid_at = NOW()
                WHERE id = %s
                """,
                (normalized_hash, order_id),
            )
            if acc_id:
                cur.execute(
                    """
                    UPDATE netflix_accounts
                    SET access_expires_at = GREATEST(COALESCE(access_expires_at, NOW()), NOW()) + INTERVAL '30 days'
                    WHERE id = %s
                    """,
                    (acc_id,),
                )
        conn.commit()

    context.user_data.pop("pl_bep20_order_id", None)
    await checking.edit_text(
        f"{em('emoji_check')} <b>Pay Later #{order_id} Settled!</b>\n\n"
        f"• <b>Received:</b> {html.escape(label)}\n"
        f"• <b>Mail Access:</b> Restored &amp; extended to <b>30 days</b>!",
        parse_mode="HTML",
        reply_markup=back_home_keyboard(),
    )
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            f"{em('emoji_check')} <b>Pay Later #{order_id} Paid via Binance (BEP20)</b>\n"
            f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
            f"Amount: {html.escape(label)}"
        ),
        parse_mode="HTML",
    )
    return ConversationHandler.END


async def receive_qris_screenshot(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    if not update.message.photo:
        await update.message.reply_text(
            f"{em('emoji_warn')} Please send a <b>payment screenshot (photo)</b>, or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_QRIS_SS

    mode = context.user_data.get("qris_mode", "deposit")
    merchant = context.user_data.get("qris_merchant", "avee")
    order_id = context.user_data.get("qris_order_id")
    photo_file_id = update.message.photo[-1].file_id

    checking = await update.message.reply_text(
        f"{em('emoji_ai')} Analyzing your <b>{merchant.upper()} QRIS</b> screenshot with AI...",
        parse_mode="HTML",
    )

    tg_file = await context.bot.get_file(photo_file_id)
    img_bytes = bytes(await tg_file.download_as_bytearray())

    expected_usd = None
    if mode == "paylater" and order_id:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT amount_usd FROM paylater_orders WHERE id = %s", (order_id,))
                r = cur.fetchone()
                if r:
                    expected_usd = Decimal(str(r[0]))

    ai_res = await validate_qris_screenshot_ai(img_bytes, merchant, expected_usd)
    ai_valid = bool(ai_res.get("valid"))
    ai_conf = str(ai_res.get("confidence", "low")).upper()
    ai_merchant = str(ai_res.get("merchant", "unknown"))
    ai_amount = str(ai_res.get("amount_idr", "unknown"))
    ai_reason = str(ai_res.get("reason", "N/A"))
    verdict_badge = f"{em('emoji_check')} VALID" if ai_valid else f"{em('emoji_cross')} SUSPICIOUS / INVALID"

    if mode == "paylater" and order_id:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE paylater_orders
                    SET status = 'pending_review',
                        payment_method = %s,
                        payment_proof = %s,
                        ai_verdict = %s
                    WHERE id = %s
                    """,
                    (f"qris_{merchant}", photo_file_id, json.dumps(ai_res), order_id),
                )
            conn.commit()

        admin_caption = (
            f"{em('emoji_qris')} <b>Pay Later #{order_id} — {merchant.upper()} QRIS Proof</b>\n"
            f"User: {html.escape(user.full_name)} (@{html.escape(user.username or 'N/A')}, ID: <code>{user.id}</code>)\n"
            f"Due: <code>${expected_usd:.2f} USD</code>\n\n"
            f"{em('emoji_ai')} <b>AI Verdict:</b> {verdict_badge} ({html.escape(ai_conf)})\n"
            f"• Merchant: <code>{html.escape(ai_merchant)}</code>\n"
            f"• Amount: <code>{html.escape(ai_amount)}</code>\n"
            f"• Reason: <i>{html.escape(ai_reason)}</i>"
        )
        admin_kb = InlineKeyboardMarkup([
            [
                styled_btn("Approve & Restore", callback_data=f"pl_approve_{order_id}", style="success", emoji_key="emoji_check"),
                styled_btn("Reject", callback_data=f"pl_reject_{order_id}", style="danger", emoji_key="emoji_cross"),
            ]
        ])
        await context.bot.send_photo(
            chat_id=ADMIN_CHAT_ID,
            photo=photo_file_id,
            caption=admin_caption,
            parse_mode="HTML",
            reply_markup=admin_kb,
        )
        await checking.edit_text(
            f"{em('emoji_ai')} <b>AI Check Complete</b>\n"
            f"Result: {verdict_badge}\n"
            f"Reason: <i>{html.escape(ai_reason)}</i>\n\n"
            "Your screenshot has been sent to Admin for final approval.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
    else:
        admin_caption = (
            f"{em('emoji_qris')} <b>QRIS Deposit Proof ({merchant.upper()})</b>\n"
            f"User: {html.escape(user.full_name)} (@{html.escape(user.username or 'N/A')}, ID: <code>{user.id}</code>)\n"
            f"Custom credit: <code>/addbalance {user.id} 5.00</code>\n\n"
            f"{em('emoji_ai')} <b>AI Verdict:</b> {verdict_badge} ({html.escape(ai_conf)})\n"
            f"• Merchant: <code>{html.escape(ai_merchant)}</code>\n"
            f"• Amount: <code>{html.escape(ai_amount)}</code>\n"
            f"• Reason: <i>{html.escape(ai_reason)}</i>"
        )
        quick_kb = InlineKeyboardMarkup([
            [
                styled_btn("+$5", callback_data=f"qris_credit_{user.id}_5", style="success"),
                styled_btn("+$7", callback_data=f"qris_credit_{user.id}_7", style="success"),
                styled_btn("+$10", callback_data=f"qris_credit_{user.id}_10", style="success"),
            ],
            [styled_btn("Reject Deposit", callback_data=f"qris_reject_{user.id}", style="danger", emoji_key="emoji_cross")],
        ])
        await context.bot.send_photo(
            chat_id=ADMIN_CHAT_ID,
            photo=photo_file_id,
            caption=admin_caption,
            parse_mode="HTML",
            reply_markup=quick_kb,
        )
        await checking.edit_text(
            f"{em('emoji_ai')} <b>AI Check Complete</b>\n"
            f"Result: {verdict_badge}\n"
            f"Reason: <i>{html.escape(ai_reason)}</i>\n\n"
            "Admin has been notified and will credit your wallet shortly.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )

    context.user_data.pop("qris_mode", None)
    context.user_data.pop("qris_order_id", None)
    context.user_data.pop("qris_merchant", None)
    return ConversationHandler.END


async def handle_qris_quick_credit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_assistant_or_admin(query.from_user):
        await query.answer("Unauthorized.", show_alert=True)
        return
    await query.answer()

    parts = query.data.split("_")
    action = parts[1]  # credit or reject
    target_id = int(parts[2])

    if action == "reject":
        try:
            await query.edit_message_caption(
                caption=f"{em('emoji_cross')} <b>QRIS Deposit REJECTED</b> (User: <code>{target_id}</code>)",
                parse_mode="HTML",
            )
        except Exception:
            pass
        try:
            await context.bot.send_message(
                chat_id=target_id,
                text=(
                    f"{em('emoji_cross')} <b>QRIS Deposit Rejected</b>\n\n"
                    f"Your payment screenshot could not be verified. Contact <b>@{html.escape(ADMIN_USERNAME)}</b> if this is a mistake."
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    amount = Decimal(parts[3]).quantize(Decimal("0.0001"))
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (telegram_id, balance_usd)
                VALUES (%s, %s)
                ON CONFLICT (telegram_id) DO UPDATE
                SET balance_usd = users.balance_usd + EXCLUDED.balance_usd
                RETURNING balance_usd
                """,
                (target_id, amount),
            )
            new_bal = Decimal(str(cur.fetchone()[0]))
            cur.execute(
                "INSERT INTO deposits (telegram_id, method, tx_ref, amount_usd) VALUES (%s, 'qris_quick', %s, %s)",
                (target_id, f"qris_{target_id}_{int(datetime.now(timezone.utc).timestamp())}", amount),
            )
        conn.commit()

    try:
        await query.edit_message_caption(
            caption=(
                f"{em('emoji_check')} <b>Credited ${amount:.2f} USD</b> to <code>{target_id}</code>\n"
                f"New Balance: <code>${new_bal:.2f} USD</code>"
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass
    try:
        await context.bot.send_message(
            chat_id=target_id,
            text=(
                f"{em('emoji_check')} <b>QRIS Deposit Approved!</b>\n\n"
                f"• <b>Credited:</b> <code>${amount:.2f} USD</code>\n"
                f"• <b>New Wallet Balance:</b> <code>${new_bal:.2f} USD</code>"
            ),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Go to Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")]
            ]),
        )
    except Exception:
        pass


async def handle_paylater_admin_decision(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_assistant_or_admin(query.from_user):
        await query.answer("Unauthorized.", show_alert=True)
        return
    await query.answer()

    parts = query.data.split("_")
    action = parts[1]  # approve, reject, extend, reset, ban
    target_num = int(parts[2])

    if action == "ban":
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET is_banned = TRUE, paylater_allowed = FALSE WHERE telegram_id = %s",
                    (target_num,),
                )
            conn.commit()
        await query.message.reply_text(
            f"{em('emoji_cross')} User <code>{target_num}</code> has been <b>banned</b> and blocked from Pay Later.",
            parse_mode="HTML",
        )
        return

    order_id = target_num
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.telegram_id, p.account_id, p.amount_usd, a.email
                FROM paylater_orders p
                LEFT JOIN netflix_accounts a ON a.id = p.account_id
                WHERE p.id = %s
                """,
                (order_id,),
            )
            row = cur.fetchone()
            if not row:
                await query.message.reply_text("Pay Later order not found.")
                return
            buyer_id, acc_id, amt, acc_email = row

            if action == "reset":
                if not acc_email:
                    await query.message.reply_text("No account email linked to this order.")
                    return
                status_msg = await query.message.reply_text(
                    f"{em('emoji_refresh')} Triggering Netflix password reset for <code>{html.escape(acc_email)}</code>...",
                    parse_mode="HTML",
                )
                try:
                    ok, msg = await asyncio.wait_for(trigger_netflix_reset_sync(acc_email, "US"), timeout=60.0)
                except Exception as exc:
                    ok, msg = False, f"Error: {html.escape(str(exc))}"
                await status_msg.edit_text(f"{em('emoji_check') if ok else em('emoji_warn')} {msg}", parse_mode="HTML")
                return

            if action == "extend":
                cur.execute(
                    """
                    UPDATE paylater_orders
                    SET status = 'unpaid', due_at = GREATEST(due_at, NOW()) + INTERVAL '1 day', reminder_stage = 0
                    WHERE id = %s
                    RETURNING due_at
                    """,
                    (order_id,),
                )
                new_due = cur.fetchone()[0]
                if acc_id:
                    cur.execute(
                        "UPDATE netflix_accounts SET access_expires_at = %s WHERE id = %s",
                        (new_due, acc_id),
                    )
                conn.commit()
                await query.message.reply_text(
                    f"{em('emoji_check')} Extended Pay Later #{order_id} by <b>+1 day</b> (new due: <b>{new_due.strftime('%Y-%m-%d %H:%M UTC')}</b>).",
                    parse_mode="HTML",
                )
                try:
                    await context.bot.send_message(
                        chat_id=buyer_id,
                        text=(
                            f"{em('emoji_paylater')} <b>Pay Later #{order_id} Extended (+1 Day)</b>\n"
                            f"New due date: <b>{new_due.strftime('%Y-%m-%d %H:%M UTC')}</b>."
                        ),
                        parse_mode="HTML",
                    )
                except Exception:
                    pass
                return

            if action == "approve":
                cur.execute(
                    "UPDATE paylater_orders SET status = 'paid', paid_at = NOW() WHERE id = %s",
                    (order_id,),
                )
                if acc_id:
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET access_expires_at = GREATEST(COALESCE(access_expires_at, NOW()), NOW()) + INTERVAL '30 days'
                        WHERE id = %s
                        """,
                        (acc_id,),
                    )
            else:
                cur.execute(
                    "UPDATE paylater_orders SET status = 'unpaid' WHERE id = %s",
                    (order_id,),
                )
        conn.commit()

    if action == "approve":
        try:
            await query.edit_message_caption(
                caption=f"{em('emoji_check')} <b>Pay Later #{order_id} APPROVED</b> (Buyer: <code>{buyer_id}</code>)",
                parse_mode="HTML",
            )
        except Exception:
            await query.message.reply_text(
                f"{em('emoji_check')} <b>Pay Later #{order_id} marked PAID</b> (Buyer: <code>{buyer_id}</code>).",
                parse_mode="HTML",
            )
        await context.bot.send_message(
            chat_id=buyer_id,
            text=(
                f"{em('emoji_check')} <b>Pay Later #{order_id} Approved!</b>\n\n"
                "Your payment was verified. Your account access has been restored &amp; extended to <b>30 days</b>!"
            ),
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
    else:
        try:
            await query.edit_message_caption(
                caption=f"{em('emoji_cross')} <b>Pay Later #{order_id} REJECTED</b> (Buyer: <code>{buyer_id}</code>)",
                parse_mode="HTML",
            )
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=buyer_id,
            text=(
                f"{em('emoji_cross')} <b>Pay Later #{order_id} Screenshot Rejected</b>\n\n"
                "Your QRIS screenshot could not be verified. Please send a valid receipt or pay via Binance (BEP20)."
            ),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Try Paying Again", callback_data="menu_paylater", style="primary", emoji_key="emoji_paylater")]
            ]),
        )


# --- REPORT & REPLACEMENT ---

async def menu_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, email, country, service
                FROM netflix_accounts
                WHERE sold_to_telegram_id = %s AND status = 'sold'
                ORDER BY sold_at DESC NULLS LAST, id DESC
                LIMIT 10
                """,
                (user.id,),
            )
            rows = cur.fetchall()

    if not rows:
        await query.edit_message_text(
            f"{em('emoji_report')} <b>Report Account</b>\n\n"
            "You don't have any purchased accounts to report.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
        return ConversationHandler.END

    buttons = [
        [
            styled_btn(
                f"{email[:22]} ({service_label(svc)}/{country.upper()})",
                callback_data=f"report_pick_{acc_id}",
                style="danger",
                emoji_key="emoji_report",
            )
        ]
        for acc_id, email, country, svc in rows
    ]
    buttons.append([styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")])

    await query.edit_message_text(
        f"{em('emoji_report')} <b>Report Wiped / Hold Account</b>\n\n"
        "Select the account you want to report:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return ConversationHandler.END


async def report_pick_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    try:
        acc_id = int(query.data.split("report_pick_", 1)[1])
    except Exception:
        return ConversationHandler.END

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT email FROM netflix_accounts WHERE id = %s AND sold_to_telegram_id = %s",
                (acc_id, user.id),
            )
            row = cur.fetchone()

    if not row:
        await query.edit_message_text(
            f"{em('emoji_cross')} Account not found.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
        return ConversationHandler.END

    context.user_data["report_acc_id"] = acc_id
    context.user_data["report_acc_email"] = row[0]

    await query.edit_message_text(
        f"{em('emoji_report')} <b>Send Screenshot Proof</b>\n\n"
        f"{em('emoji_mail')} Account: <code>{html.escape(row[0])}</code>\n\n"
        "Please send a <b>screenshot (photo)</b> clearly showing the wiped / on-hold error.\n"
        "Our assistant will review it and approve your replacement.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [styled_btn("Cancel", callback_data="back_home", style="danger", emoji_key="emoji_cross")]
        ]),
    )
    return WAITING_REPORT_SS


async def receive_report_screenshot(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    acc_id = context.user_data.get("report_acc_id")
    acc_email = context.user_data.get("report_acc_email")

    if not acc_id or not acc_email:
        await update.message.reply_text("Session expired. Please tap Report Account again.", reply_markup=home_keyboard())
        return ConversationHandler.END

    if not update.message.photo:
        await update.message.reply_text(
            f"{em('emoji_warn')} Please send a <b>photo/screenshot</b> (not text), or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_REPORT_SS

    photo_file_id = update.message.photo[-1].file_id

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO replacement_requests (buyer_telegram_id, account_id, account_email, screenshot_file_id, status)
                VALUES (%s, %s, %s, %s, 'pending')
                RETURNING id
                """,
                (user.id, acc_id, acc_email, photo_file_id),
            )
            req_id = cur.fetchone()[0]
        conn.commit()

    assistant_id = get_assistant_chat_id()
    caption = (
        f"{em('emoji_report')} <b>Replacement Request #{req_id}</b>\n\n"
        f"{em('emoji_profile')} Buyer: {html.escape(user.full_name)} (@{html.escape(user.username or 'N/A')}, ID: <code>{user.id}</code>)\n"
        f"{em('emoji_mail')} Account: <code>{html.escape(acc_email)}</code>\n\n"
        "Validate the screenshot and choose <b>Yes</b> to give replacement or <b>No</b> to deny:"
    )
    review_kb = InlineKeyboardMarkup([
        [
            styled_btn("Yes (Give Rep)", callback_data=f"rep_yes_{req_id}", style="success", emoji_key="emoji_check"),
            styled_btn("No (Deny)", callback_data=f"rep_no_{req_id}", style="danger", emoji_key="emoji_cross"),
        ]
    ])

    try:
        await context.bot.send_photo(
            chat_id=assistant_id,
            photo=photo_file_id,
            caption=caption,
            parse_mode="HTML",
            reply_markup=review_kb,
        )
    except Exception:
        await context.bot.send_photo(
            chat_id=ADMIN_CHAT_ID,
            photo=photo_file_id,
            caption=caption + f"\n\n<i>(Note: @{ASSISTANT_USERNAME} hasn't started the bot yet, sent to Admin instead.)</i>",
            parse_mode="HTML",
            reply_markup=review_kb,
        )

    await update.message.reply_text(
        f"{em('emoji_check')} <b>Report Submitted (#{req_id})</b>\n\n"
        f"Your screenshot has been sent to our assistant (<b>@{ASSISTANT_USERNAME}</b>) for validation.\n"
        "You will be notified here as soon as it is approved.",
        parse_mode="HTML",
        reply_markup=back_home_keyboard(),
    )
    context.user_data.pop("report_acc_id", None)
    context.user_data.pop("report_acc_email", None)
    return ConversationHandler.END


async def handle_rep_decision(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not is_assistant_or_admin(query.from_user):
        await query.answer("Unauthorized.", show_alert=True)
        return
    await query.answer()

    parts = query.data.split("_")
    decision = parts[1]
    req_id = int(parts[2])

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT buyer_telegram_id, account_email, status FROM replacement_requests WHERE id = %s",
                (req_id,),
            )
            row = cur.fetchone()
            if not row:
                await query.message.reply_text("Request not found.")
                return
            buyer_id, acc_email, status = row
            if status != "pending":
                await query.message.reply_text(f"Request #{req_id} was already processed ({status}).")
                return

            new_status = "approved_wait_country" if decision == "yes" else "denied"
            cur.execute(
                "UPDATE replacement_requests SET status = %s, updated_at = NOW() WHERE id = %s",
                (new_status, req_id),
            )
        conn.commit()

    if decision == "yes":
        try:
            await query.edit_message_caption(
                caption=(
                    f"{em('emoji_check')} <b>Request #{req_id} APPROVED</b>\n"
                    f"Account: <code>{html.escape(acc_email)}</code>\n"
                    "Asked buyer to select their country (Indonesia / Malaysia)."
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass

        await context.bot.send_message(
            chat_id=buyer_id,
            text=(
                f"{em('emoji_check')} <b>Replacement Approved (#{req_id})!</b>\n\n"
                f"Your report for <code>{html.escape(acc_email)}</code> was approved.\n"
                f"{em('emoji_globe')} Please select your <b>country</b> to receive your replacement account:"
            ),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [
                    styled_btn("🇮🇩 Indonesia", callback_data=f"rep_country_{req_id}_indo", style="primary"),
                    styled_btn("🇲🇾 Malaysia", callback_data=f"rep_country_{req_id}_malay", style="primary"),
                ]
            ]),
        )
    else:
        try:
            await query.edit_message_caption(
                caption=(
                    f"{em('emoji_cross')} <b>Request #{req_id} DENIED</b>\n"
                    f"Account: <code>{html.escape(acc_email)}</code>"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass

        await context.bot.send_message(
            chat_id=buyer_id,
            text=(
                f"{em('emoji_cross')} <b>Replacement Request Denied (#{req_id})</b>\n\n"
                f"Your report for <code>{html.escape(acc_email)}</code> was not approved.\n"
                f"Contact <b>@{html.escape(ADMIN_USERNAME)}</b> if you believe this is a mistake."
            ),
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )


async def handle_rep_country_select(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    parts = query.data.split("_")
    req_id = int(parts[2])
    country = parts[3]

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT buyer_telegram_id, account_email, status
                FROM replacement_requests
                WHERE id = %s
                """,
                (req_id,),
            )
            row = cur.fetchone()
            if not row or row[0] != user.id:
                await query.edit_message_text(f"{em('emoji_cross')} Replacement request not found.", parse_mode="HTML")
                return
            if row[2] != "approved_wait_country":
                await query.edit_message_text(f"{em('emoji_warn')} This replacement was already processed.", parse_mode="HTML")
                return

    status_msg = await query.edit_message_text(
        f"{em('emoji_refresh')} Preparing your <b>{country_label(country)}</b> replacement account...",
        parse_mode="HTML",
    )

    assigned = None
    while True:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, email, password
                    FROM netflix_accounts
                    WHERE status = 'available' AND service = 'netflix' AND stock_type = 'replacement' AND country = %s
                    ORDER BY id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """,
                    (country,),
                )
                row = cur.fetchone()
                if not row:
                    break
                acc_id, email, password = row
                cur.execute(
                    "UPDATE netflix_accounts SET status = 'checking', last_checked_at = NOW() WHERE id = %s",
                    (acc_id,),
                )
            conn.commit()

        try:
            is_ok, reason = await asyncio.wait_for(
                check_netflix_credentials(email, password),
                timeout=35.0,
            )
        except asyncio.TimeoutError:
            is_ok, reason = False, "Validation timed out after 35s"
        except Exception as exc:
            is_ok, reason = False, f"Validation error: {type(exc).__name__}: {exc}"

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                if is_ok:
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET status = 'sold',
                            sold_to_telegram_id = %s,
                            sold_at = NOW(),
                            access_expires_at = NOW() + INTERVAL '30 days',
                            last_checked_at = NOW(),
                            last_error = NULL
                        WHERE id = %s
                        """,
                        (user.id, acc_id),
                    )
                    cur.execute(
                        """
                        UPDATE replacement_requests
                        SET status = 'fulfilled', chosen_country = %s, replacement_account_id = %s, updated_at = NOW()
                        WHERE id = %s
                        """,
                        (country, acc_id, req_id),
                    )
                    conn.commit()
                    clean_pwd = (password or "").split("|", 1)[0].strip()
                    assigned = {
                        "id": acc_id,
                        "email": email,
                        "password": clean_pwd,
                        "acct_country": parse_detected_country(reason),
                    }
                    break
                else:
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET status = 'invalid', last_error = %s, last_checked_at = NOW()
                        WHERE id = %s
                        """,
                        (reason[:500], acc_id),
                    )
                    conn.commit()

    if assigned:
        pwd_line = (
            f"{em('emoji_key')} Password: <code>{html.escape(assigned['password'])}</code>\n"
            if assigned["password"]
            else f"{em('emoji_key')} Login / Reset: <i>Use email + code/reset link below</i>\n"
        )
        await status_msg.edit_text(
            f"{em('emoji_check')} <b>Replacement Account Delivered!</b>\n\n"
            f"{em('emoji_globe')} Region: <b>{country_label(country)}</b>\n"
            f"{em('emoji_globe')} Account Country: <b>{html.escape(assigned['acct_country'])}</b>\n"
            f"{em('emoji_mail')} Email: <code>{html.escape(assigned['email'])}</code>\n"
            f"{pwd_line}"
            f"{em('emoji_lock')} Mail Access: <b>30 Days</b> (Sign-In, Verification, HH &amp; Reset)\n\n"
            "<i>Tap below or type your email directly in chat anytime to fetch codes/links.</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Get Code / HH / Reset", callback_data=f"get_code_{assigned['id']}", style="primary", emoji_key="emoji_lock")],
                [styled_btn("Main Menu", callback_data="back_home", style="success", emoji_key="emoji_back")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"{em('emoji_check')} <b>Replacement Delivered (#{req_id})</b>\n"
                f"Buyer: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
                f"Account Country: <b>{html.escape(assigned['acct_country'])}</b>\n"
                f"Account: <code>{html.escape(assigned['email'])}</code>"
            ),
            parse_mode="HTML",
        )
        await check_and_alert_low_stock(context, "netflix", "replacement", country)
    else:
        await status_msg.edit_text(
            f"{em('emoji_warn')} Sorry, <b>{country_label(country)}</b> replacement stock is currently empty.\n"
            f"Admin has been notified and will drop your replacement manually.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
        for notify_id in {ADMIN_CHAT_ID, get_assistant_chat_id()}:
            try:
                await context.bot.send_message(
                    chat_id=notify_id,
                    text=(
                        f"{em('emoji_report')} <b>Replacement Stock Empty!</b>\n"
                        f"Request #{req_id} for Buyer <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
                        f"Country: <b>{country_label(country)}</b>"
                    ),
                    parse_mode="HTML",
                )
            except Exception:
                pass


# --- MAIL ACCESS & DIRECT EMAIL TYPING ---

async def menu_mail_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    text = (
        f"{em('emoji_mail')} <b>Email Access — Get Code / Link</b>\n\n"
        "Type and send the <b>account email</b> you purchased (e.g. <code>rex867@gmail.com</code>).\n"
        "<i>Tip: You can also type your email directly in this chat anytime without tapping this button!</i>\n\n"
        "Supported automatically (Netflix &amp; Disney+):\n"
        f"• {em('emoji_lock')} Sign-In Code\n"
        f"• {em('emoji_check')} Verification Code\n"
        f"• {em('emoji_house')} Household / Temporary Access Link\n"
        f"• {em('emoji_key')} Password Reset Link"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("Cancel", callback_data="back_home", style="danger", emoji_key="emoji_cross")]
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    return WAITING_MAIL_LOOKUP


async def _run_mail_check_and_notify(
    *,
    user,
    acc_id: int,
    acc_email: str,
    expires_at,
    reply_target,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    now = datetime.now(timezone.utc)
    if expires_at is not None:
        exp_dt = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
        if exp_dt < now:
            await reply_target.reply_text(
                f"{em('emoji_cross')} <b>Email Access Removed / Expired</b>\n\n"
                f"Your mail access for <code>{html.escape(acc_email)}</code> expired on "
                f"<b>{exp_dt.strftime('%Y-%m-%d')}</b>.\n"
                f"If this is a Pay Later account, settle your due to regain access immediately, or contact <b>@{html.escape(ADMIN_USERNAME)}</b>.",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [styled_btn("Pay Later / Dues", callback_data="menu_paylater", style="danger", emoji_key="emoji_paylater")],
                    [styled_btn("Main Menu", callback_data="back_home", emoji_key="emoji_back")],
                ]),
            )
            return

    checking = await reply_target.reply_text(
        f"{em('emoji_refresh')} Checking inbox for <code>{html.escape(acc_email)}</code>...",
        parse_mode="HTML",
    )

    try:
        ok, category, result_msg = await asyncio.wait_for(
            asyncio.to_thread(fetch_netflix_mail_sync, acc_email, 20),
            timeout=25.0,
        )
    except asyncio.TimeoutError:
        ok, category, result_msg = False, "Timeout", f"{em('emoji_warn')} Inbox check timed out. Please try again."

    await checking.edit_text(
        result_msg,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([
            [styled_btn("Check Again", callback_data=f"get_code_{acc_id}", style="primary", emoji_key="emoji_refresh")],
            [styled_btn("Main Menu", callback_data="back_home", emoji_key="emoji_back")],
        ]),
    )

    try:
        status_icon = em("emoji_check") if ok else em("emoji_warn")
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"{em('emoji_mail')} <b>Mail Access Request</b>\n"
                f"User: {html.escape(user.full_name)} (@{html.escape(user.username or 'N/A')}, ID: <code>{user.id}</code>)\n"
                f"Account: <code>{html.escape(acc_email)}</code>\n"
                f"Result: {status_icon} <b>{html.escape(category)}</b>"
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass


async def receive_mail_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    typed_email = update.message.text.strip().lower()
    user = update.effective_user

    if "@" not in typed_email or " " in typed_email:
        await update.message.reply_text(
            f"{em('emoji_warn')} Please send a valid email address (e.g. <code>rex867@gmail.com</code>) or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_MAIL_LOOKUP

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, email, access_expires_at
                FROM netflix_accounts
                WHERE LOWER(email) = %s AND sold_to_telegram_id = %s
                LIMIT 1
                """,
                (typed_email, user.id),
            )
            row = cur.fetchone()

    if not row:
        await update.message.reply_text(
            f"{em('emoji_cross')} <code>{html.escape(typed_email)}</code> was not found in your purchased accounts.\n"
            "Make sure you typed the exact email you bought, or tap /start.",
            parse_mode="HTML",
            reply_markup=back_home_keyboard(),
        )
        return ConversationHandler.END

    acc_id, acc_email, expires_at = row
    await _run_mail_check_and_notify(
        user=user,
        acc_id=acc_id,
        acc_email=acc_email,
        expires_at=expires_at,
        reply_target=update.message,
        context=context,
    )
    return ConversationHandler.END


async def handle_direct_email_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    text = update.message.text.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", text):
        return

    user = update.effective_user
    if is_user_banned(user.id):
        return

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, email, access_expires_at
                FROM netflix_accounts
                WHERE LOWER(email) = %s AND sold_to_telegram_id = %s
                LIMIT 1
                """,
                (text, user.id),
            )
            row = cur.fetchone()

    if not row:
        await update.message.reply_text(
            f"{em('emoji_cross')} <code>{html.escape(text)}</code> was not found in your purchased accounts.",
            parse_mode="HTML",
        )
        return

    acc_id, acc_email, expires_at = row
    await _run_mail_check_and_notify(
        user=user,
        acc_id=acc_id,
        acc_email=acc_email,
        expires_at=expires_at,
        reply_target=update.message,
        context=context,
    )


async def handle_get_code(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Checking inbox...")
    user = query.from_user

    try:
        acc_id = int(query.data.split("get_code_", 1)[1])
    except Exception:
        return

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT email, access_expires_at
                FROM netflix_accounts
                WHERE id = %s AND sold_to_telegram_id = %s
                """,
                (acc_id, user.id),
            )
            row = cur.fetchone()

    if not row:
        await query.message.reply_text(f"{em('emoji_cross')} Account not found or does not belong to you.", parse_mode="HTML")
        return

    acc_email, expires_at = row
    await _run_mail_check_and_notify(
        user=user,
        acc_id=acc_id,
        acc_email=acc_email,
        expires_at=expires_at,
        reply_target=query.message,
        context=context,
    )


# --- PROFILE, ORDERS, SUPPORT, SHOP ---

async def menu_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    balance = ensure_user(user)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM orders WHERE telegram_id = %s", (user.id,))
            order_count = cur.fetchone()[0]

    pl_status = f"{em('emoji_check')} Eligible" if can_use_paylater(user.id) else f"{em('emoji_lock')} Locked (1 paid order required)"
    text = (
        f"{em('emoji_profile')} <b>My Profile</b>\n\n"
        f"• <b>Name:</b> {html.escape(user.full_name)}\n"
        f"• <b>Telegram ID:</b> <code>{user.id}</code>\n"
        f"• <b>Wallet Balance:</b> <code>${balance:.2f} USD</code>\n"
        f"• <b>Total Orders:</b> <b>{order_count}</b>\n"
        f"• <b>Pay Later:</b> {pl_status}"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("My Orders & Mail Access", callback_data="menu_orders", style="primary", emoji_key="emoji_box")],
        [styled_btn("Pay Later / Dues", callback_data="menu_paylater", style="primary", emoji_key="emoji_paylater")],
        [styled_btn("Deposit Funds", callback_data="menu_deposit", style="success", emoji_key="emoji_deposit")],
        [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


async def menu_orders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, email, password, country, stock_type, access_expires_at, service
                FROM netflix_accounts
                WHERE sold_to_telegram_id = %s AND status = 'sold'
                ORDER BY sold_at DESC NULLS LAST, id DESC
                LIMIT 5
                """,
                (user.id,),
            )
            rows = cur.fetchall()

    if not rows:
        await query.edit_message_text(
            f"{em('emoji_box')} <b>My Orders</b>\n\nYou haven't placed any orders yet.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Go to Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")],
                [styled_btn("Back to Profile", callback_data="menu_profile", emoji_key="emoji_back")],
            ]),
        )
        return

    now = datetime.now(timezone.utc)
    lines = [f"{em('emoji_box')} <b>Your Recent Accounts</b>\n"]
    buttons = []
    for acc_id, acc_email, raw_pwd, country, stype, exp_at, svc in rows:
        clean_pwd = (raw_pwd or "").split("|", 1)[0].strip()
        exp_str = "Active"
        if exp_at:
            exp_dt = exp_at if exp_at.tzinfo else exp_at.replace(tzinfo=timezone.utc)
            if exp_dt < now:
                exp_str = f"Expired ({exp_dt.strftime('%Y-%m-%d')})"
            else:
                days_left = max(0, (exp_dt - now).days)
                exp_str = f"{days_left}d left ({exp_dt.strftime('%Y-%m-%d')})"

        tag = "REP" if stype == "replacement" else service_label(svc).upper()
        pwd_line = (
            f"  {em('emoji_key')} <code>{html.escape(clean_pwd)}</code>\n"
            if clean_pwd
            else f"  {em('emoji_key')} <i>Login / reset via email OTP</i>\n"
        )
        lines.append(
            f"• <b>[{tag} · {country_label(country)}]</b>\n"
            f"  {em('emoji_mail')} <code>{html.escape(acc_email)}</code>\n"
            f"{pwd_line}"
            f"  {em('emoji_lock')} Mail Access: <b>{exp_str}</b>\n"
        )
        buttons.append([
            styled_btn(f"Code: {acc_email[:20]}", callback_data=f"get_code_{acc_id}", style="primary", emoji_key="emoji_lock")
        ])

    buttons.append([styled_btn("Report Account", callback_data="menu_report", style="danger", emoji_key="emoji_report")])
    buttons.append([styled_btn("Back to Profile", callback_data="menu_profile", emoji_key="emoji_back")])
    await query.edit_message_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def menu_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    text = (
        f"{em('emoji_support')} <b>Customer Support</b>\n\n"
        "Need help with a deposit, order, Pay Later due, or account issue?\n"
        f"Contact our admin directly: <b>@{html.escape(ADMIN_USERNAME)}</b>"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn(f"Contact @{ADMIN_USERNAME}", url=f"https://t.me/{ADMIN_USERNAME}", style="success", emoji_key="emoji_support")],
        [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


async def menu_shop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    nf_price = get_account_price_usd()
    dp_price = get_disney_price_usd()
    balance = get_balance(query.from_user.id)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT service, country, COUNT(*)
                FROM netflix_accounts
                WHERE status = 'available' AND stock_type = 'new'
                GROUP BY service, country
                """
            )
            counts = {(r[0], r[1]): r[2] for r in cur.fetchall()}

    indo_stock = counts.get(("netflix", "indo"), 0)
    malay_stock = counts.get(("netflix", "malay"), 0)
    disney_stock = sum(v for (svc, _), v in counts.items() if svc == "disney")

    text = (
        f"{em('emoji_shop')} <b>Shop — Available Products</b>\n\n"
        f"{em('emoji_netflix')} <b>Netflix Monthly</b>\n"
        "<blockquote>"
        f"• <b>Price:</b> <code>${nf_price:.2f} USD</code>\n"
        f"• <b>🇮🇩 Indonesia Stock:</b> <code>{indo_stock}</code>\n"
        f"• <b>🇲🇾 Malaysia Stock:</b> <code>{malay_stock}</code>\n"
        "• <b>Includes:</b> 30-day Mail Access (Sign-In, HH, Reset)"
        "</blockquote>\n\n"
        f"{em('emoji_disney')} <b>Disney+ (Email + OTP / Reset)</b>\n"
        "<blockquote>"
        f"• <b>Price:</b> <code>${dp_price:.2f} USD</code>\n"
        f"• <b>Stock:</b> <code>{disney_stock}</code>\n"
        "• <b>Includes:</b> 30-day Mail Access (login &amp; reset code via bot)"
        "</blockquote>\n\n"
        f"{em('emoji_wallet')} <b>Your Wallet:</b> <code>${balance:.2f} USD</code>\n\n"
        "Choose a product below to buy (or use Pay Later):"
    )
    keyboard = InlineKeyboardMarkup([
        [
            styled_btn(f"🇮🇩 Buy Indo (${nf_price:.2f})", callback_data="buy_netflix_indo", style="primary", emoji_key="emoji_netflix"),
            styled_btn(f"🇲🇾 Buy Malay (${nf_price:.2f})", callback_data="buy_netflix_malay", style="primary", emoji_key="emoji_netflix"),
        ],
        [
            styled_btn(f"Buy Disney+ (${dp_price:.2f})", callback_data="buy_disney", style="primary", emoji_key="emoji_disney"),
        ],
        [
            styled_btn(f"Pay Later ({PAYLATER_DAYS} Days)", callback_data="menu_paylater", style="success", emoji_key="emoji_paylater"),
            styled_btn("Deposit", callback_data="menu_deposit", style="success", emoji_key="emoji_deposit"),
        ],
        [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


# --- DEPOSITS (BEP20 & QRIS WITH AI CHECK) ---

async def menu_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    balance = get_balance(query.from_user.id)

    text = (
        f"{em('emoji_deposit')} <b>Deposit to Wallet</b>\n\n"
        f"{em('emoji_wallet')} Current Balance: <b>${balance:.2f} USD</b>\n\n"
        "Choose a deposit method:"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("BEP20 (Auto Tx)", callback_data="deposit_bep20", style="primary", emoji_key="emoji_wallet")],
        [
            styled_btn("Avee QRIS", callback_data="deposit_qris_avee", style="success", emoji_key="emoji_qris"),
            styled_btn("Orla QRIS", callback_data="deposit_qris_orla", style="success", emoji_key="emoji_qris"),
        ],
        [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    return ConversationHandler.END


async def deposit_qris_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    which = "orla" if query.data.endswith("_orla") else "avee"

    context.user_data["qris_mode"] = "deposit"
    context.user_data["qris_merchant"] = which
    context.user_data.pop("qris_order_id", None)

    file_id = get_setting(f"qris_{which}_file_id", "").strip()
    caption = (
        f"{em('emoji_qris')} <b>{which.upper()} QRIS Deposit</b>\n\n"
        "1. Scan the QRIS code and pay your desired amount.\n"
        f"2. Send the <b>payment screenshot (photo)</b> right here.\n"
        f"{em('emoji_ai')} AI will verify your receipt and alert Admin to credit your wallet."
    )
    kb = InlineKeyboardMarkup([
        [styled_btn("Cancel", callback_data="menu_deposit", style="danger", emoji_key="emoji_cross")]
    ])

    if file_id:
        await query.message.reply_photo(photo=file_id, caption=caption, parse_mode="HTML", reply_markup=kb)
    elif QRIS_IMAGE_URL:
        await query.message.reply_photo(photo=QRIS_IMAGE_URL, caption=caption, parse_mode="HTML", reply_markup=kb)
    else:
        await query.edit_message_text(
            caption + "\n\n<i>(Admin hasn't uploaded this QRIS photo yet via /setqris.)</i>",
            parse_mode="HTML",
            reply_markup=kb,
        )
    return WAITING_QRIS_SS


async def deposit_bep20(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    text = (
        f"{em('emoji_warn')} <b>Exact amount confirmation</b>\n\n"
        "<blockquote>"
        f"{em('emoji_deposit')} <b>Deposit</b>\n"
        "• <b>Method:</b> USDT / USDC / BNB (BEP20)\n"
        "• <b>Network:</b> BNB Smart Chain (BEP20)"
        "</blockquote>\n\n"
        f"{em('emoji_check')} <b>Pay on the next screen</b> so your transaction hash can be verified automatically.\n\n"
        f"{em('emoji_warn')} <b>Wrong network or failed tx = delay.</b>\n"
        "<i>Make sure you send on BNB Smart Chain (BEP20) and paste the valid <code>0x...</code> transaction hash on the next step.</i>"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("Okay I understand", callback_data="bep20_confirm_ok", style="success", emoji_key="emoji_check")],
        [styled_btn("Back", callback_data="menu_deposit", style="danger", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    return ConversationHandler.END


async def bep20_confirm_ok(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    text = (
        f"{em('emoji_wallet')} <b>Deposit via BEP20 (BNB Smart Chain)</b>\n\n"
        "Send <b>USDT / USDC / BNB (BEP20)</b> to:\n"
        f"<code>{BEP20_WALLET}</code>\n\n"
        f"{em('emoji_warn')} Use <b>BNB Smart Chain (BEP20)</b> only.\n"
        "Once sent, <b>paste your Transaction Hash (<code>0x...</code>)</b> here to credit your wallet:"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("Cancel", callback_data="menu_deposit", style="danger", emoji_key="emoji_cross")]
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    return WAITING_DEPOSIT_TX


async def inspect_bep20_deposit(tx_hash: str) -> tuple[bool, str, Decimal]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        receipt_resp = await client.post(
            BSC_RPC_URL,
            json={"jsonrpc": "2.0", "method": "eth_getTransactionReceipt", "params": [tx_hash], "id": 1},
        )
        receipt = receipt_resp.json().get("result")
        if not receipt:
            return False, "Transaction not found yet. Wait a few seconds and send the hash again.", Decimal("0")
        if receipt.get("status") != "0x1":
            return False, "Transaction failed on-chain.", Decimal("0")

        for log in receipt.get("logs", []):
            topics = log.get("topics", [])
            if len(topics) >= 3 and topics[0].lower() == TRANSFER_TOPIC:
                to_addr = "0x" + topics[2][-40:].lower()
                if to_addr == BEP20_WALLET:
                    contract = log.get("address", "").lower()
                    raw_amount = int(log.get("data", "0x0"), 16)
                    symbol, decimals, is_usd = KNOWN_TOKENS.get(contract, ("TOKEN", 18, False))
                    amount = Decimal(raw_amount) / (Decimal(10) ** decimals)
                    if is_usd and amount > 0:
                        return True, f"{amount:g} {symbol}", amount.quantize(Decimal("0.0001"))

        tx_resp = await client.post(
            BSC_RPC_URL,
            json={"jsonrpc": "2.0", "method": "eth_getTransactionByHash", "params": [tx_hash], "id": 2},
        )
        tx = tx_resp.json().get("result")
        if tx and (tx.get("to") or "").lower() == BEP20_WALLET:
            value_wei = int(tx.get("value", "0x0"), 16)
            bnb_amount = Decimal(value_wei) / (Decimal(10) ** 18)
            bnb_price = await get_bnb_usd_price(client)
            if bnb_amount > 0 and bnb_price:
                usd_val = (bnb_amount * bnb_price).quantize(Decimal("0.0001"))
                return True, f"{bnb_amount:g} BNB (~${usd_val:.2f} USD)", usd_val

        return False, "No transfer to our BEP20 wallet found in this transaction.", Decimal("0")


async def receive_deposit_tx(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    tx_hash = update.message.text.strip()
    if not re.fullmatch(r"0x[a-fA-F0-9]{64}", tx_hash):
        await update.message.reply_text(
            f"{em('emoji_warn')} Invalid hash format. Send a 66-character <code>0x...</code> transaction hash or /start.",
            parse_mode="HTML",
        )
        return WAITING_DEPOSIT_TX

    normalized_hash = tx_hash.lower()
    user = update.effective_user
    ensure_user(user)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM deposits WHERE tx_ref = %s", (normalized_hash,))
            if cur.fetchone():
                await update.message.reply_text(
                    f"{em('emoji_cross')} This transaction hash has <b>already been credited</b>.",
                    parse_mode="HTML",
                )
                return ConversationHandler.END

    checking_msg = await update.message.reply_text(
        f"{em('emoji_refresh')} Verifying BEP20 transaction on BNB Smart Chain...",
        parse_mode="HTML",
    )
    ok, label, usd_amount = await inspect_bep20_deposit(normalized_hash)

    if not ok or usd_amount <= 0:
        await checking_msg.edit_text(
            f"{em('emoji_warn')} {html.escape(label)}\n\nSend another hash or /start.",
            parse_mode="HTML",
        )
        return WAITING_DEPOSIT_TX

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO deposits (telegram_id, method, tx_ref, amount_usd)
                VALUES (%s, 'bep20', %s, %s)
                """,
                (user.id, normalized_hash, usd_amount),
            )
            cur.execute(
                """
                UPDATE users
                SET balance_usd = balance_usd + %s
                WHERE telegram_id = %s
                RETURNING balance_usd
                """,
                (usd_amount, user.id),
            )
            new_balance = Decimal(str(cur.fetchone()[0]))
        conn.commit()

    await checking_msg.edit_text(
        f"{em('emoji_check')} <b>Deposit Confirmed!</b>\n\n"
        f"• <b>Received:</b> {html.escape(label)}\n"
        f"• <b>Credited:</b> <code>${usd_amount:.2f} USD</code>\n"
        f"• <b>New Wallet Balance:</b> <code>${new_balance:.2f} USD</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [styled_btn("Go to Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")]
        ]),
    )
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            f"{em('emoji_deposit')} <b>BEP20 Wallet Deposit</b>\n"
            f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
            f"Amount: {html.escape(label)} (<code>${usd_amount:.2f}</code>)\n"
            f"Tx: <code>https://bscscan.com/tx/{normalized_hash}</code>"
        ),
        parse_mode="HTML",
    )
    return ConversationHandler.END


# --- DIRECT WALLET PURCHASES ---

async def buy_disney(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    ensure_user(user)
    price = get_disney_price_usd()

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET balance_usd = balance_usd - %s
                WHERE telegram_id = %s AND balance_usd >= %s
                RETURNING balance_usd
                """,
                (price, user.id, price),
            )
            updated = cur.fetchone()
        conn.commit()

    if not updated:
        bal = get_balance(user.id)
        await query.edit_message_text(
            f"{em('emoji_cross')} <b>Insufficient Wallet Balance</b>\n\n"
            f"Price: <b>${price:.2f} USD</b>\n"
            f"Your Balance: <b>${bal:.2f} USD</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn(f"Use Pay Later ({PAYLATER_DAYS}d)", callback_data="menu_paylater", style="primary", emoji_key="emoji_paylater")],
                [styled_btn("Deposit Funds", callback_data="menu_deposit", style="success", emoji_key="emoji_deposit")],
                [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
            ]),
        )
        return

    assigned_account = None
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, email
                FROM netflix_accounts
                WHERE status = 'available' AND service = 'disney' AND stock_type = 'new'
                ORDER BY id ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1
                """
            )
            row = cur.fetchone()
            if row:
                acc_id, email = row
                cur.execute(
                    """
                    UPDATE netflix_accounts
                    SET status = 'sold',
                        sold_to_telegram_id = %s,
                        sold_at = NOW(),
                        access_expires_at = NOW() + INTERVAL '30 days',
                        last_checked_at = NOW(),
                        last_error = NULL
                    WHERE id = %s
                    """,
                    (user.id, acc_id),
                )
                cur.execute(
                    """
                    INSERT INTO orders (telegram_id, product_name, payment_method, amount_usd, account_id, status)
                    VALUES (%s, 'Disney+ Monthly', 'wallet', %s, %s, 'fulfilled')
                    """,
                    (user.id, price, acc_id),
                )
                conn.commit()
                assigned_account = {"id": acc_id, "email": email}
            else:
                cur.execute(
                    "UPDATE users SET balance_usd = balance_usd + %s WHERE telegram_id = %s",
                    (price, user.id),
                )
                conn.commit()

    if assigned_account:
        await query.edit_message_text(
            f"{em('emoji_disney')} <b>Disney+ Account Delivered!</b>\n\n"
            f"{em('emoji_mail')} Email: <code>{html.escape(assigned_account['email'])}</code>\n"
            f"{em('emoji_key')} Login / Reset: <i>Use the email on Disney+, then tap below or type the email here for your code.</i>\n"
            f"{em('emoji_lock')} Mail Access: <b>30 Days</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Get Code / Reset Link", callback_data=f"get_code_{assigned_account['id']}", style="primary", emoji_key="emoji_lock")],
                [styled_btn("Main Menu", callback_data="back_home", style="success", emoji_key="emoji_back")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"{em('emoji_disney')} <b>Disney+ Sold</b>\n"
                f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
                f"Account: <code>{html.escape(assigned_account['email'])}</code>\n"
                f"Paid: <code>${price:.2f} USD</code> (Wallet)"
            ),
            parse_mode="HTML",
        )
        await check_and_alert_low_stock(context, "disney", "new", "global")
    else:
        await query.edit_message_text(
            f"{em('emoji_warn')} No <b>Disney+</b> stock available right now. "
            f"<b>${price:.2f} USD</b> has been automatically refunded to your wallet.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Back to Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")],
                [styled_btn("Contact Support", callback_data="menu_support", style="success", emoji_key="emoji_support")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=f"{em('emoji_report')} <b>Disney+ Stock Empty</b> — User <code>{user.id}</code> refunded <code>${price:.2f}</code>.",
            parse_mode="HTML",
        )


async def buy_netflix_country(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    ensure_user(user)
    price = get_account_price_usd()
    country = "malay" if query.data.endswith("_malay") else "indo"

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET balance_usd = balance_usd - %s
                WHERE telegram_id = %s AND balance_usd >= %s
                RETURNING balance_usd
                """,
                (price, user.id, price),
            )
            updated = cur.fetchone()
        conn.commit()

    if not updated:
        bal = get_balance(user.id)
        await query.edit_message_text(
            f"{em('emoji_cross')} <b>Insufficient Wallet Balance</b>\n\n"
            f"Price: <b>${price:.2f} USD</b>\n"
            f"Your Balance: <b>${bal:.2f} USD</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn(f"Use Pay Later ({PAYLATER_DAYS}d)", callback_data="menu_paylater", style="primary", emoji_key="emoji_paylater")],
                [styled_btn("Deposit Funds", callback_data="menu_deposit", style="success", emoji_key="emoji_deposit")],
                [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
            ]),
        )
        return

    status_msg = await query.edit_message_text(
        f"{em('emoji_refresh')} Payment deducted. Checking &amp; validating <b>{country_label(country)}</b> Netflix stock...",
        parse_mode="HTML",
    )

    assigned_account = None
    while True:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, email, password
                    FROM netflix_accounts
                    WHERE status = 'available' AND service = 'netflix' AND stock_type = 'new' AND country = %s
                    ORDER BY id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """,
                    (country,),
                )
                row = cur.fetchone()
                if not row:
                    break
                acc_id, email, password = row
                cur.execute(
                    "UPDATE netflix_accounts SET status = 'checking', last_checked_at = NOW() WHERE id = %s",
                    (acc_id,),
                )
            conn.commit()

        try:
            is_ok, reason = await asyncio.wait_for(
                check_netflix_credentials(email, password),
                timeout=35.0,
            )
        except asyncio.TimeoutError:
            is_ok, reason = False, "Validation timed out after 35s"
        except Exception as exc:
            is_ok, reason = False, f"Validation error: {type(exc).__name__}: {exc}"

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                if is_ok:
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET status = 'sold',
                            sold_to_telegram_id = %s,
                            sold_at = NOW(),
                            access_expires_at = NOW() + INTERVAL '30 days',
                            last_checked_at = NOW(),
                            last_error = NULL
                        WHERE id = %s
                        """,
                        (user.id, acc_id),
                    )
                    cur.execute(
                        """
                        INSERT INTO orders (telegram_id, product_name, payment_method, amount_usd, account_id, status)
                        VALUES (%s, %s, 'wallet', %s, %s, 'fulfilled')
                        """,
                        (user.id, f"Netflix Monthly ({country.upper()})", price, acc_id),
                    )
                    conn.commit()
                    clean_password = (password or "").split("|", 1)[0].strip()
                    assigned_account = {
                        "id": acc_id,
                        "email": email,
                        "password": clean_password,
                        "acct_country": parse_detected_country(reason),
                    }
                    break
                else:
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET status = 'invalid', last_error = %s, last_checked_at = NOW()
                        WHERE id = %s
                        """,
                        (reason[:500], acc_id),
                    )
                    conn.commit()

    if assigned_account:
        pwd_line = (
            f"{em('emoji_key')} Password: <code>{html.escape(assigned_account['password'])}</code>\n"
            if assigned_account["password"]
            else f"{em('emoji_key')} Login / Reset: <i>Use email + code/reset link below</i>\n"
        )
        await status_msg.edit_text(
            f"{em('emoji_netflix')} <b>Netflix Monthly Delivered!</b>\n\n"
            f"{em('emoji_globe')} Region: <b>{country_label(country)}</b>\n"
            f"{em('emoji_globe')} Account Country: <b>{html.escape(assigned_account['acct_country'])}</b>\n"
            f"{em('emoji_mail')} Email: <code>{html.escape(assigned_account['email'])}</code>\n"
            f"{pwd_line}"
            f"{em('emoji_lock')} Mail Access: <b>30 Days</b> (Sign-In, Verification, HH &amp; Reset)\n\n"
            "<i>Tap below or type your email directly in chat anytime to get codes/links.</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Get Code / HH / Reset", callback_data=f"get_code_{assigned_account['id']}", style="primary", emoji_key="emoji_lock")],
                [styled_btn("Main Menu", callback_data="back_home", style="success", emoji_key="emoji_back")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"{em('emoji_netflix')} <b>Netflix Monthly Sold ({country_label(country)})</b>\n"
                f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
                f"Account: <code>{html.escape(assigned_account['email'])}</code> ({html.escape(assigned_account['acct_country'])})\n"
                f"Paid: <code>${price:.2f} USD</code> (Wallet)"
            ),
            parse_mode="HTML",
        )
        await check_and_alert_low_stock(context, "netflix", "new", country)
    else:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET balance_usd = balance_usd + %s WHERE telegram_id = %s",
                    (price, user.id),
                )
            conn.commit()

        await status_msg.edit_text(
            f"{em('emoji_warn')} No valid <b>{country_label(country)}</b> accounts were in stock. "
            f"<b>${price:.2f} USD</b> has been automatically refunded to your wallet.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Back to Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")],
                [styled_btn("Contact Support", callback_data="menu_support", style="success", emoji_key="emoji_support")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=f"{em('emoji_report')} <b>{country_label(country)} Stock Empty</b> — User <code>{user.id}</code> refunded <code>${price:.2f}</code>.",
            parse_mode="HTML",
        )


# --- ADMIN: DUES DASHBOARD & PAYLATER WHITELIST ---

async def cmd_dues(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.id, p.telegram_id, p.amount_usd, p.due_at, p.status, a.email, u.username
                FROM paylater_orders p
                LEFT JOIN netflix_accounts a ON a.id = p.account_id
                LEFT JOIN users u ON u.telegram_id = p.telegram_id
                WHERE p.status IN ('unpaid', 'overdue_revoked', 'pending_review')
                ORDER BY p.due_at ASC
                LIMIT 10
                """
            )
            rows = cur.fetchall()

    if not rows:
        await update.message.reply_text(f"{em('emoji_check')} No active Pay Later dues right now.", parse_mode="HTML")
        return

    for order_id, buyer_id, amt, due_at, status, acc_email, uname in rows:
        due_str = due_at.strftime("%Y-%m-%d %H:%M UTC")
        text = (
            f"{em('emoji_paylater')} <b>Order #{order_id}</b> [{html.escape(status.upper())}]\n"
            f"• Buyer: <code>{buyer_id}</code> (@{html.escape(uname or 'N/A')})\n"
            f"• Account: <code>{html.escape(acc_email or 'N/A')}</code>\n"
            f"• Due: <code>${Decimal(str(amt)):.2f} USD</code> by <b>{due_str}</b>"
        )
        kb = InlineKeyboardMarkup([
            [
                styled_btn("Mark Paid", callback_data=f"pl_approve_{order_id}", style="success", emoji_key="emoji_check"),
                styled_btn("Extend +1d", callback_data=f"pl_extend_{order_id}", style="primary", emoji_key="emoji_paylater"),
            ],
            [
                styled_btn("Send Reset", callback_data=f"pl_reset_{order_id}", style="danger", emoji_key="emoji_key"),
                styled_btn("Ban User", callback_data=f"pl_ban_{buyer_id}", style="danger", emoji_key="emoji_cross"),
            ],
        ])
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb)


async def cmd_allowpaylater(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Usage: <code>/allowpaylater &lt;telegram_id&gt;</code>", parse_mode="HTML")
        return
    try:
        uid = int(context.args[0])
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (telegram_id, paylater_allowed, is_banned)
                    VALUES (%s, TRUE, FALSE)
                    ON CONFLICT (telegram_id) DO UPDATE SET paylater_allowed = TRUE, is_banned = FALSE
                    """,
                    (uid,),
                )
            conn.commit()
        await update.message.reply_text(f"{em('emoji_check')} Enabled Pay Later for <code>{uid}</code>.", parse_mode="HTML")
    except ValueError:
        await update.message.reply_text("Invalid Telegram ID.")


async def cmd_revokepaylater(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Usage: <code>/revokepaylater &lt;telegram_id&gt;</code>", parse_mode="HTML")
        return
    try:
        uid = int(context.args[0])
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE users SET paylater_allowed = FALSE WHERE telegram_id = %s", (uid,))
            conn.commit()
        await update.message.reply_text(f"{em('emoji_cross')} Revoked Pay Later whitelist for <code>{uid}</code>.", parse_mode="HTML")
    except ValueError:
        await update.message.reply_text("Invalid Telegram ID.")


# --- ADMIN: SET QRIS PHOTOS ---

async def cmd_setqris_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    await update.message.reply_text(
        f"{em('emoji_qris')} <b>Set QRIS Photo</b>\n\nWhich QRIS do you want to upload/update?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [
                styled_btn("Avee QRIS", callback_data="setqris_avee", style="primary", emoji_key="emoji_qris"),
                styled_btn("Orla QRIS", callback_data="setqris_orla", style="success", emoji_key="emoji_qris"),
            ],
            [styled_btn("Cancel", callback_data="back_home", style="danger", emoji_key="emoji_cross")],
        ]),
    )
    return WAITING_QRIS_PHOTO


async def handle_setqris_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    which = "orla" if query.data == "setqris_orla" else "avee"
    context.user_data["setqris_target"] = which
    await query.edit_message_text(
        f"{em('emoji_qris')} Send the <b>{which.upper()} QRIS</b> photo now (or /cancel):",
        parse_mode="HTML",
    )
    return WAITING_QRIS_PHOTO


async def receive_qris_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    which = context.user_data.get("setqris_target")
    if not which or not update.message.photo:
        await update.message.reply_text(f"{em('emoji_warn')} Please send a photo (not text), or /cancel.", parse_mode="HTML")
        return WAITING_QRIS_PHOTO

    file_id = update.message.photo[-1].file_id
    set_setting(f"qris_{which}_file_id", file_id)
    context.user_data.pop("setqris_target", None)
    await update.message.reply_text(
        f"{em('emoji_check')} Saved <b>{which.upper()} QRIS</b> photo!",
        parse_mode="HTML",
    )
    return ConversationHandler.END


# --- ADMIN: ADD STOCK ---

async def cmd_addaccount_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    context.user_data["add_mode"] = "single"
    context.user_data["prefill_account"] = " ".join(context.args).strip()

    await update.message.reply_text(
        f"{em('emoji_box')} <b>Select Service to add stock:</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [
                styled_btn("Netflix", callback_data="addsvc_netflix", style="primary", emoji_key="emoji_netflix"),
                styled_btn("Disney+ (Email only)", callback_data="addsvc_disney", style="success", emoji_key="emoji_disney"),
            ],
            [styled_btn("Cancel", callback_data="back_home", style="danger", emoji_key="emoji_cross")],
        ]),
    )
    return WAITING_ADD_SERVICE


async def cmd_addbulk_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    context.user_data["add_mode"] = "bulk"
    context.user_data["prefill_account"] = ""

    await update.message.reply_text(
        f"{em('emoji_box')} <b>Select Service for bulk stock:</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [
                styled_btn("Netflix", callback_data="addsvc_netflix", style="primary", emoji_key="emoji_netflix"),
                styled_btn("Disney+ (Email only)", callback_data="addsvc_disney", style="success", emoji_key="emoji_disney"),
            ],
            [styled_btn("Cancel", callback_data="back_home", style="danger", emoji_key="emoji_cross")],
        ]),
    )
    return WAITING_ADD_SERVICE


async def handle_add_service(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    service = "disney" if query.data == "addsvc_disney" else "netflix"
    context.user_data["add_service"] = service

    if service == "disney":
        context.user_data["add_stock_type"] = "new"
        context.user_data["add_country"] = "global"
        mode = context.user_data.get("add_mode", "single")
        prefill = context.user_data.get("prefill_account", "")

        if mode == "single" and "@" in prefill:
            ok, msg = add_single_account(
                prefill, "", stock_type="new", country="global", service="disney"
            )
            await query.edit_message_text(f"{em('emoji_check') if ok else em('emoji_warn')} {msg}", parse_mode="HTML")
            return ConversationHandler.END

        if mode == "single":
            await query.edit_message_text(
                f"{em('emoji_disney')} Adding to <b>DISNEY+ (Email Only)</b>\n\n"
                "Send the email address (e.g. <code>user@example.com</code>), or /cancel:",
                parse_mode="HTML",
            )
            return WAITING_SINGLE_ACCOUNT

        await query.edit_message_text(
            f"{em('emoji_disney')} Adding Bulk to <b>DISNEY+ (Email Only)</b>\n\n"
            "Paste one email per line (no password needed), or /cancel:",
            parse_mode="HTML",
        )
        return WAITING_BULK_ACCOUNTS

    await query.edit_message_text(
        f"{em('emoji_box')} <b>Where do you want to add Netflix stock?</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [
                styled_btn("New Stock", callback_data="addtype_new", style="primary", emoji_key="emoji_shop"),
                styled_btn("Replacement Stock", callback_data="addtype_replacement", style="success", emoji_key="emoji_refresh"),
            ],
            [styled_btn("Cancel", callback_data="back_home", style="danger", emoji_key="emoji_cross")],
        ]),
    )
    return WAITING_ADD_STOCK_TYPE


async def handle_add_stock_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    stock_type = "replacement" if query.data == "addtype_replacement" else "new"
    context.user_data["add_stock_type"] = stock_type

    await query.edit_message_text(
        f"{em('emoji_globe')} <b>Select Country for {stock_type.upper()} stock:</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [
                styled_btn("🇮🇩 Indonesia", callback_data="addcountry_indo", style="primary"),
                styled_btn("🇲🇾 Malaysia", callback_data="addcountry_malay", style="primary"),
            ],
            [styled_btn("Cancel", callback_data="back_home", style="danger", emoji_key="emoji_cross")],
        ]),
    )
    return WAITING_ADD_COUNTRY


async def handle_add_country(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    country = "malay" if query.data == "addcountry_malay" else "indo"
    stock_type = context.user_data.get("add_stock_type", "new")
    mode = context.user_data.get("add_mode", "single")
    prefill = context.user_data.get("prefill_account", "")

    context.user_data["add_country"] = country

    if mode == "single" and "@" in prefill:
        if ":" in prefill:
            email, password = prefill.split(":", 1)
        else:
            email, password = prefill, ""
        ok, msg = add_single_account(email, password, stock_type=stock_type, country=country, service="netflix")
        await query.edit_message_text(f"{em('emoji_check') if ok else em('emoji_warn')} {msg}", parse_mode="HTML")
        return ConversationHandler.END

    if mode == "single":
        await query.edit_message_text(
            f"{em('emoji_box')} Adding to <b>NETFLIX / {stock_type.upper()} / {country_label(country)}</b>\n\n"
            "Send the account email (e.g. <code>email@example.com</code>), or /cancel:",
            parse_mode="HTML",
        )
        return WAITING_SINGLE_ACCOUNT

    await query.edit_message_text(
        f"{em('emoji_box')} Adding Bulk to <b>NETFLIX / {stock_type.upper()} / {country_label(country)}</b>\n\n"
        "Paste one email per line (no password/cookie needed), or /cancel:",
        parse_mode="HTML",
    )
    return WAITING_BULK_ACCOUNTS


async def receive_single_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    raw = update.message.text.strip()
    service = context.user_data.get("add_service", "netflix")
    stock_type = context.user_data.get("add_stock_type", "new")
    country = context.user_data.get("add_country", "indo")

    if ":" in raw:
        email, password = raw.split(":", 1)
    else:
        email, password = raw, ""

    if service == "disney":
        ok, msg = add_single_account(email, password, stock_type="new", country="global", service="disney")
    else:
        ok, msg = add_single_account(email, password, stock_type=stock_type, country=country, service="netflix")

    await update.message.reply_text(f"{em('emoji_check') if ok else em('emoji_warn')} {msg}", parse_mode="HTML")
    return ConversationHandler.END


async def cmd_addbulk_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    service = context.user_data.get("add_service", "netflix")
    stock_type = context.user_data.get("add_stock_type", "new")
    country = context.user_data.get("add_country", "indo")
    added, skipped = 0, 0
    for ln in update.message.text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        if ":" in ln:
            email, password = ln.split(":", 1)
        else:
            email, password = ln, ""
        if service == "disney":
            ok, _ = add_single_account(email, password, stock_type="new", country="global", service="disney")
        else:
            ok, _ = add_single_account(email, password, stock_type=stock_type, country=country, service="netflix")
        if ok:
            added += 1
        else:
            skipped += 1
    await update.message.reply_text(
        f"{em('emoji_check')} Added <b>{added}</b> to <b>{service_label(service).upper()} / {stock_type.upper()} / {country_label(country)}</b> (skipped <b>{skipped}</b>).",
        parse_mode="HTML",
    )
    return ConversationHandler.END


# --- ADMIN: IMAP CHECK & PASSWORD RESET TOOLS ---

async def cmd_checkimap(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Usage: <code>/checkimap email@domain.com</code>", parse_mode="HTML")
        return

    target_email = context.args[0].strip().lower()
    checking = await update.message.reply_text(
        f"{em('emoji_refresh')} Checking last 2 Netflix emails for <code>{html.escape(target_email)}</code>...",
        parse_mode="HTML",
    )
    try:
        status, detail = await asyncio.wait_for(
            asyncio.to_thread(check_netflix_imap_status_sync, target_email, 50),
            timeout=25.0,
        )
    except asyncio.TimeoutError:
        status, detail = "unknown", "IMAP check timed out"

    icon = em("emoji_check") if status == "valid" else (em("emoji_cross") if status == "invalid" else em("emoji_warn"))
    await checking.edit_text(
        f"{icon} <b>{status.upper()}</b> — <code>{html.escape(target_email)}</code>\n{html.escape(detail)}",
        parse_mode="HTML",
    )


async def cmd_resetpass(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Usage: <code>/resetpass email@domain.com:BR</code>", parse_mode="HTML")
        return

    raw = context.args[0].strip()
    if ":" in raw:
        target_email, country_code = raw.split(":", 1)
    else:
        target_email, country_code = raw, "us"

    target_email = target_email.strip().lower()
    country_code = country_code.strip().upper() or "US"

    if "@" not in target_email:
        await update.message.reply_text(f"{em('emoji_warn')} Invalid email format.", parse_mode="HTML")
        return

    status_msg = await update.message.reply_text(
        f"{em('emoji_refresh')} Opening <code>netflix.com/{country_code.lower()}/loginhelp</code> via <b>{country_code}</b> residential proxy...",
        parse_mode="HTML",
    )

    try:
        ok, msg = await asyncio.wait_for(trigger_netflix_reset_sync(target_email, country_code), timeout=60.0)
    except asyncio.TimeoutError:
        ok, msg = False, "Timed out after 60s (proxy slow or blocked)."
    except Exception as exc:
        ok, msg = False, f"Error: {html.escape(str(exc))}"

    icon = em("emoji_check") if ok else em("emoji_warn")
    await status_msg.edit_text(f"{icon} {msg}", parse_mode="HTML")


async def cmd_changepass(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if len(context.args) < 2:
        await update.message.reply_text(
            "Usage: <code>/changepass email@domain.com:CC NewPass123</code>\n"
            "(<code>:CC</code> is optional, defaults to <code>US</code>)",
            parse_mode="HTML",
        )
        return

    raw_target = context.args[0].strip()
    new_password = context.args[1].strip()
    if ":" in raw_target:
        target_email, cc = raw_target.split(":", 1)
    else:
        target_email, cc = raw_target, "US"
    target_email = target_email.strip().lower()
    cc = cc.strip().upper() or "US"

    status_msg = await update.message.reply_text(
        f"{em('emoji_refresh')} Looking for reset link for <code>{html.escape(target_email)}</code>...",
        parse_mode="HTML",
    )

    try:
        ok, link_or_err = await asyncio.wait_for(
            asyncio.to_thread(fetch_reset_link_sync, target_email, 30),
            timeout=25.0,
        )
    except asyncio.TimeoutError:
        ok, link_or_err = False, "Timed out checking IMAP."

    if not ok:
        await status_msg.edit_text(f"{em('emoji_warn')} {html.escape(link_or_err)}", parse_mode="HTML")
        return

    await status_msg.edit_text(
        f"{em('emoji_refresh')} Reset link found. Changing password via <b>{cc}</b> proxy...",
        parse_mode="HTML",
    )

    try:
        changed, result_msg = await asyncio.wait_for(
            change_password_via_link_sync(link_or_err, new_password, cc),
            timeout=60.0,
        )
    except asyncio.TimeoutError:
        changed, result_msg = False, "Timed out after 60s."
    except Exception as exc:
        changed, result_msg = False, f"Error: {html.escape(str(exc))}"

    icon = em("emoji_check") if changed else em("emoji_warn")
    await status_msg.edit_text(f"{icon} <b>{html.escape(target_email)}</b>: {result_msg}", parse_mode="HTML")


async def cmd_bulkchangepass_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END

    context.user_data.pop("bulk_cp_password", None)
    await update.message.reply_text(
        f"{em('emoji_key')} <b>Bulk Password Change</b>\n\n"
        "Step 1/2: Send the <b>new password</b> to apply to all accounts (e.g. <code>xxccvv24</code>), or /cancel.",
        parse_mode="HTML",
    )
    return WAITING_BULK_CHANGEPASS_PW


async def cmd_bulkchangepass_password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END

    new_password = update.message.text.strip()
    if len(new_password) < 4 or any(ch.isspace() for ch in new_password):
        await update.message.reply_text(
            f"{em('emoji_warn')} Password must be at least 4 characters with no spaces. Try again or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_BULK_CHANGEPASS_PW

    context.user_data["bulk_cp_password"] = new_password
    await update.message.reply_text(
        f"{em('emoji_refresh')} Step 2/2: Paste one account per line in <code>email:CC</code> format "
        "(defaults to <code>US</code> if no country is given):\n"
        "<code>eidan1212021996@outlook.com:FR\nuser2@domain.com:BR</code>\n\n"
        "Send /cancel to abort.",
        parse_mode="HTML",
    )
    return WAITING_BULK_CHANGEPASS_LIST


async def cmd_bulkchangepass_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END

    new_password = context.user_data.get("bulk_cp_password", "")
    if not new_password:
        await update.message.reply_text(f"{em('emoji_warn')} Session expired. Run /bulkchangepass again.", parse_mode="HTML")
        return ConversationHandler.END

    jobs: list[tuple[str, str]] = []
    malformed: list[str] = []

    for raw in update.message.text.splitlines():
        cleaned = raw.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        parsed = _parse_reset_line(cleaned)
        if parsed:
            jobs.append(parsed)
        else:
            malformed.append(cleaned)

    if not jobs:
        await update.message.reply_text(
            f"{em('emoji_warn')} No valid <code>email:CC</code> lines found. Paste valid lines or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_BULK_CHANGEPASS_LIST

    status_msg = await update.message.reply_text(
        f"{em('emoji_refresh')} Starting bulk password change for <b>{len(jobs)}</b> account(s)...",
        parse_mode="HTML",
    )

    changed: list[str] = []
    failed: list[str] = [f"{html.escape(m)} (invalid format)" for m in malformed]
    retry_lines: list[str] = []

    for idx, (target_email, cc) in enumerate(jobs, start=1):
        try:
            await status_msg.edit_text(
                f"{em('emoji_refresh')} Processing <b>[{idx}/{len(jobs)}]</b> "
                f"<code>{html.escape(target_email)}</code> (<b>{html.escape(cc)}</b>)...",
                parse_mode="HTML",
            )
        except Exception:
            pass

        try:
            ok, link_or_err = await asyncio.wait_for(
                asyncio.to_thread(fetch_reset_link_sync, target_email, 30),
                timeout=25.0,
            )
        except asyncio.TimeoutError:
            ok, link_or_err = False, "Timed out checking IMAP."

        if not ok:
            short_err = re.sub(r"<[^>]+>", "", link_or_err).strip()[:100]
            failed.append(f"{html.escape(target_email)} ({html.escape(cc)}) — {html.escape(short_err)}")
            retry_lines.append(f"{target_email}:{cc}")
        else:
            try:
                done, result_msg = await asyncio.wait_for(
                    change_password_via_link_sync(link_or_err, new_password, cc),
                    timeout=60.0,
                )
            except asyncio.TimeoutError:
                done, result_msg = False, "Timed out after 60s."
            except Exception as exc:
                done, result_msg = False, str(exc)

            if done:
                changed.append(f"{html.escape(target_email)} ({html.escape(cc)})")
            else:
                short_res = re.sub(r"<[^>]+>", "", result_msg).strip()[:100]
                failed.append(f"{html.escape(target_email)} ({html.escape(cc)}) — {html.escape(short_res)}")
                retry_lines.append(f"{target_email}:{cc}")

        if idx < len(jobs):
            await asyncio.sleep(2.5)

    context.user_data.pop("bulk_cp_password", None)

    changed_block = "\n".join(f"• <code>{c}</code>" for c in changed) or "<i>None</i>"
    failed_block = "\n".join(f"• {f}" for f in failed) or "<i>None</i>"
    retry_block = (
        f"\n\n<b>Copy-Paste Failed List:</b>\n<code>{html.escape(chr(10).join(retry_lines))}</code>"
        if retry_lines
        else ""
    )

    summary = (
        f"{em('emoji_check')} <b>Bulk Password Change Complete</b> "
        f"(Changed: <b>{len(changed)}</b> | Failed: <b>{len(failed)}</b>)\n"
        f"New Password: <code>{html.escape(new_password)}</code>\n\n"
        f"<b>Changed:</b>\n{changed_block}\n\n"
        f"<b>Not Changed / Failed:</b>\n{failed_block}{retry_block}"
    )

    if len(summary) <= 4000:
        await status_msg.edit_text(summary, parse_mode="HTML")
    else:
        await status_msg.edit_text(
            f"{em('emoji_check')} Bulk password change complete: <b>{len(changed)}</b> changed, <b>{len(failed)}</b> failed.",
            parse_mode="HTML",
        )
        for chunk_start in range(0, len(summary), 3800):
            await update.message.reply_text(summary[chunk_start:chunk_start + 3800], parse_mode="HTML")

    return ConversationHandler.END


async def cmd_bulkreset_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END

    await update.message.reply_text(
        f"{em('emoji_refresh')} <b>Bulk Password Reset</b>\n\n"
        "Paste one account per line in <code>email:CC</code> format (default is <code>US</code> if no country is given):\n"
        "<code>user1@domain.com:BR\nuser2@domain.com:JP\nuser3@domain.com:US</code>\n\n"
        "Send /cancel to abort.",
        parse_mode="HTML",
    )
    return WAITING_BULK_RESET


async def cmd_bulkreset_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END

    lines = update.message.text.splitlines()
    jobs: list[tuple[str, str]] = []
    malformed: list[str] = []

    for raw in lines:
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        parsed = _parse_reset_line(raw)
        if parsed:
            jobs.append(parsed)
        else:
            malformed.append(raw.strip())

    if not jobs:
        await update.message.reply_text(
            f"{em('emoji_warn')} No valid <code>email:CC</code> lines found. Send valid lines or /cancel.",
            parse_mode="HTML",
        )
        return WAITING_BULK_RESET

    status_msg = await update.message.reply_text(
        f"{em('emoji_refresh')} Starting bulk reset for <b>{len(jobs)}</b> account(s)...",
        parse_mode="HTML",
    )

    sent: list[str] = []
    failed: list[str] = [f"{html.escape(m)} (invalid format)" for m in malformed]
    retry_lines: list[str] = []

    for idx, (target_email, cc) in enumerate(jobs, start=1):
        try:
            await status_msg.edit_text(
                f"{em('emoji_refresh')} Processing <b>[{idx}/{len(jobs)}]</b> "
                f"<code>{html.escape(target_email)}</code> (<b>{html.escape(cc)}</b>)...",
                parse_mode="HTML",
            )
        except Exception:
            pass

        try:
            ok, msg = await asyncio.wait_for(trigger_netflix_reset_sync(target_email, cc), timeout=60.0)
        except asyncio.TimeoutError:
            ok, msg = False, "Timed out after 60s"
        except Exception as exc:
            ok, msg = False, str(exc)

        if ok:
            sent.append(f"{html.escape(target_email)} ({html.escape(cc)})")
        else:
            short_reason = re.sub(r"<[^>]+>", "", msg).strip()[:100]
            failed.append(f"{html.escape(target_email)} ({html.escape(cc)}) — {html.escape(short_reason)}")
            retry_lines.append(f"{target_email}:{cc}")

        if idx < len(jobs):
            await asyncio.sleep(2.5)

    sent_block = "\n".join(f"• <code>{s}</code>" for s in sent) or "<i>None</i>"
    failed_block = "\n".join(f"• {f}" for f in failed) or "<i>None</i>"
    retry_block = (
        f"\n\n<b>Copy-Paste Failed List:</b>\n<code>{html.escape(chr(10).join(retry_lines))}</code>"
        if retry_lines
        else ""
    )

    summary = (
        f"{em('emoji_check')} <b>Bulk Reset Complete</b> "
        f"(Sent: <b>{len(sent)}</b> | Failed: <b>{len(failed)}</b>)\n\n"
        f"<b>Sent:</b>\n{sent_block}\n\n"
        f"<b>Not Sent / Failed:</b>\n{failed_block}{retry_block}"
    )

    if len(summary) <= 4000:
        await status_msg.edit_text(summary, parse_mode="HTML")
    else:
        await status_msg.edit_text(
            f"{em('emoji_check')} Bulk reset complete: <b>{len(sent)}</b> sent, <b>{len(failed)}</b> failed.",
            parse_mode="HTML",
        )
        for chunk_start in range(0, len(summary), 3800):
            await update.message.reply_text(summary[chunk_start:chunk_start + 3800], parse_mode="HTML")

    return ConversationHandler.END


# --- OTHER ADMIN COMMANDS ---

async def cmd_renew(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text(
            "Usage: <code>/renew &lt;email&gt; [days]</code>\nExample: <code>/renew rex867@gmail.com 30</code>",
            parse_mode="HTML",
        )
        return

    target_email = context.args[0].strip().lower()
    days = 30
    if len(context.args) >= 2:
        try:
            days = int(context.args[1])
            if days <= 0:
                raise ValueError()
        except ValueError:
            await update.message.reply_text("Days must be a positive number (e.g. 30).")
            return

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE netflix_accounts
                SET access_expires_at = GREATEST(COALESCE(access_expires_at, NOW()), NOW()) + (%s || ' days')::INTERVAL,
                    renewal_reminded = FALSE
                WHERE LOWER(email) = %s AND status = 'sold'
                RETURNING email, sold_to_telegram_id, access_expires_at
                """,
                (str(days), target_email),
            )
            row = cur.fetchone()
        conn.commit()

    if not row:
        await update.message.reply_text(
            f"{em('emoji_warn')} Sold account <code>{html.escape(target_email)}</code> not found.",
            parse_mode="HTML",
        )
        return

    acc_email, buyer_id, new_exp = row
    exp_str = new_exp.strftime("%Y-%m-%d")
    await update.message.reply_text(
        f"{em('emoji_check')} Renewed mail access for <code>{html.escape(acc_email)}</code> by <b>{days} days</b>.\n"
        f"New expiry: <b>{exp_str}</b> (Buyer ID: <code>{buyer_id}</code>)",
        parse_mode="HTML",
    )
    if buyer_id:
        try:
            await context.bot.send_message(
                chat_id=buyer_id,
                text=(
                    f"{em('emoji_check')} <b>Mail Access Renewed!</b>\n\n"
                    f"Account: <code>{html.escape(acc_email)}</code>\n"
                    f"Extended by: <b>{days} days</b> (valid until <b>{exp_str}</b>)"
                ),
                parse_mode="HTML",
            )
        except Exception:
            pass


async def cmd_setemojis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return

    msg = update.message.reply_to_message or update.message
    entities = msg.entities or []
    ids = [e.custom_emoji_id for e in entities if e.type == "custom_emoji" and e.custom_emoji_id]

    if not ids:
        order_lines = "\n".join(
            f"{i}. {k.replace('emoji_', '').title()} ({EMOJI_FALLBACKS[k]})"
            for i, k in enumerate(EMOJI_SETTING_KEYS, 1)
        )
        await update.message.reply_text(
            f"Send <code>/setemojis</code> with up to {len(EMOJI_SETTING_KEYS)} Telegram Premium emojis in one message (or reply to a message with them).\n\n"
            f"<b>Order:</b>\n{order_lines}",
            parse_mode="HTML",
        )
        return

    saved = []
    for key, cid in zip(EMOJI_SETTING_KEYS, ids):
        set_setting(key, cid)
        saved.append(f"• <code>{key}</code> = <code>{cid}</code>")

    await update.message.reply_text(
        f"{em('emoji_check')} <b>Saved custom emojis!</b> Run /start to see them.\n\n" + "\n".join(saved),
        parse_mode="HTML",
    )


async def cmd_setemoji(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return

    msg = update.message
    entities = msg.entities or []
    ids = [e.custom_emoji_id for e in entities if e.type == "custom_emoji" and e.custom_emoji_id]

    if not context.args or not ids:
        await msg.reply_text(
            "Usage: <code>/setemoji &lt;number or name&gt; &lt;premium_emoji&gt;</code>\n"
            "Example: <code>/setemoji 21 🕒</code> or <code>/setemoji paylater 🕒</code>",
            parse_mode="HTML",
        )
        return

    target = context.args[0].strip().lower()
    key = None
    if target.isdigit():
        idx = int(target) - 1
        if 0 <= idx < len(EMOJI_SETTING_KEYS):
            key = EMOJI_SETTING_KEYS[idx]
    else:
        candidate = target if target.startswith("emoji_") else f"emoji_{target}"
        if candidate in EMOJI_SETTING_KEYS:
            key = candidate

    if not key:
        await msg.reply_text(
            f"{em('emoji_warn')} Invalid slot. Use 1–{len(EMOJI_SETTING_KEYS)} or a name like <code>paylater</code>, <code>shop</code>, <code>qris</code>.",
            parse_mode="HTML",
        )
        return

    set_setting(key, ids[0])
    await msg.reply_text(
        f"{em('emoji_check')} Updated <code>{key}</code> = <code>{ids[0]}</code>. Run /start to see it.",
        parse_mode="HTML",
    )


async def cmd_setprice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text(
            f"Current Netflix price: <b>${get_account_price_usd():.2f}</b>\n"
            f"Current Disney+ price: <b>${get_disney_price_usd():.2f}</b>",
            parse_mode="HTML",
        )
        return
    try:
        p = Decimal(context.args[0])
        if p <= 0:
            raise ValueError()
        set_account_price_usd(p.quantize(Decimal("0.01")))
        await update.message.reply_text(f"{em('emoji_check')} Netflix price set to <b>${p:.2f} USD</b>.", parse_mode="HTML")
    except Exception:
        await update.message.reply_text("Usage: <code>/setprice 5.00</code>", parse_mode="HTML")


async def cmd_setdisneyprice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text(f"Current Disney+ price: <b>${get_disney_price_usd():.2f}</b>", parse_mode="HTML")
        return
    try:
        p = Decimal(context.args[0])
        if p <= 0:
            raise ValueError()
        set_disney_price_usd(p.quantize(Decimal("0.01")))
        await update.message.reply_text(f"{em('emoji_check')} Disney+ price set to <b>${p:.2f} USD</b>.", parse_mode="HTML")
    except Exception:
        await update.message.reply_text("Usage: <code>/setdisneyprice 4.00</code>", parse_mode="HTML")


async def cmd_setchannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text(
            f"Current channel: {html.escape(get_channel_url())}\nUsage: <code>/setchannel https://t.me/yourchannel</code>",
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
        return
    raw = context.args[0].strip()
    if raw.startswith("@"):
        raw = f"https://t.me/{raw.lstrip('@')}"
    elif not raw.startswith("http://") and not raw.startswith("https://"):
        raw = f"https://t.me/{raw}"
    set_channel_url(raw)
    await update.message.reply_text(f"{em('emoji_check')} Channel link updated to: {raw}", parse_mode="HTML", disable_web_page_preview=True)


async def cmd_addbalance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if len(context.args) != 2:
        await update.message.reply_text("Usage: <code>/addbalance &lt;telegram_id&gt; &lt;amount&gt;</code>", parse_mode="HTML")
        return
    try:
        target_id = int(context.args[0])
        amount = Decimal(context.args[1]).quantize(Decimal("0.0001"))
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (telegram_id, balance_usd)
                    VALUES (%s, %s)
                    ON CONFLICT (telegram_id) DO UPDATE
                    SET balance_usd = users.balance_usd + EXCLUDED.balance_usd
                    RETURNING balance_usd
                    """,
                    (target_id, amount),
                )
                new_bal = Decimal(str(cur.fetchone()[0]))
            conn.commit()
        await update.message.reply_text(
            f"{em('emoji_check')} Added <code>${amount:.2f}</code> to <code>{target_id}</code>. New balance: <code>${new_bal:.2f}</code>.",
            parse_mode="HTML",
        )
    except Exception as e:
        await update.message.reply_text(f"{em('emoji_warn')} Error: <code>{html.escape(str(e))}</code>", parse_mode="HTML")


async def cmd_stock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT service, stock_type, country, COUNT(*)
                FROM netflix_accounts
                WHERE status = 'available'
                GROUP BY service, stock_type, country
                """
            )
            avail = {(r[0], r[1], r[2]): r[3] for r in cur.fetchall()}
            cur.execute("SELECT status, COUNT(*) FROM netflix_accounts GROUP BY status")
            totals = dict(cur.fetchall())

    disney_avail = sum(v for (svc, _, _), v in avail.items() if svc == "disney")
    await update.message.reply_text(
        f"{em('emoji_box')} <b>Stock</b>\n"
        f"(Netflix: <b>${get_account_price_usd():.2f}</b> | Disney+: <b>${get_disney_price_usd():.2f}</b>)\n\n"
        f"<b>Netflix New Stock (Available):</b>\n"
        f"• 🇮🇩 Indo: <b>{avail.get(('netflix', 'new', 'indo'), 0)}</b>\n"
        f"• 🇲🇾 Malay: <b>{avail.get(('netflix', 'new', 'malay'), 0)}</b>\n\n"
        f"<b>Netflix Replacement Stock (Available):</b>\n"
        f"• 🇮🇩 Indo: <b>{avail.get(('netflix', 'replacement', 'indo'), 0)}</b>\n"
        f"• 🇲🇾 Malay: <b>{avail.get(('netflix', 'replacement', 'malay'), 0)}</b>\n\n"
        f"<b>Disney+ Stock (Available):</b> <b>{disney_avail}</b>\n\n"
        f"Sold: <b>{totals.get('sold', 0)}</b> | Checking: <b>{totals.get('checking', 0)}</b> | Invalid: <b>{totals.get('invalid', 0)}</b>",
        parse_mode="HTML",
    )


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*), COALESCE(SUM(balance_usd), 0) FROM users")
            user_count, total_wallet = cur.fetchone()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(amount_usd), 0) FROM deposits")
            dep_count, total_dep = cur.fetchone()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(amount_usd), 0) FROM orders")
            ord_count, total_rev = cur.fetchone()
            cur.execute("SELECT COUNT(*) FROM replacement_requests WHERE status = 'pending'")
            pending_reps = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM paylater_orders WHERE status IN ('unpaid', 'overdue_revoked', 'pending_review')")
            active_pl = cur.fetchone()[0]
    await update.message.reply_text(
        f"{em('emoji_box')} <b>Bot Statistics</b>\n\n"
        f"• <b>Total Users:</b> {user_count}\n"
        f"• <b>User Wallet Balances:</b> <code>${Decimal(str(total_wallet)):.2f}</code>\n"
        f"• <b>Total Deposits:</b> {dep_count} (<code>${Decimal(str(total_dep)):.2f}</code>)\n"
        f"• <b>Total Orders:</b> {ord_count} (<code>${Decimal(str(total_rev)):.2f}</code>)\n"
        f"• <b>Active Pay Later Dues:</b> {active_pl}\n"
        f"• <b>Pending Replacements:</b> {pending_reps}\n"
        f"• <b>IMAP Configured:</b> {em('emoji_check') + ' Yes' if (IMAP_EMAIL and IMAP_APP_PASSWORD) else em('emoji_cross') + ' No'}\n"
        f"• <b>AI Validator:</b> {em('emoji_check') + ' Ready' if GEMINI_API_KEY else em('emoji_cross') + ' No Key'}",
        parse_mode="HTML",
    )


async def cmd_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Usage: <code>/user &lt;telegram_id&gt;</code>", parse_mode="HTML")
        return
    try:
        uid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Invalid Telegram ID.")
        return

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT telegram_id, username, full_name, balance_usd, paylater_allowed, is_banned FROM users WHERE telegram_id = %s",
                (uid,),
            )
            u = cur.fetchone()
            if not u:
                await update.message.reply_text(f"User <code>{uid}</code> not found.", parse_mode="HTML")
                return
            cur.execute("SELECT COUNT(*) FROM orders WHERE telegram_id = %s", (uid,))
            ord_cnt = cur.fetchone()[0]
            cur.execute("SELECT COALESCE(SUM(amount_usd), 0) FROM deposits WHERE telegram_id = %s", (uid,))
            dep_sum = Decimal(str(cur.fetchone()[0]))

    await update.message.reply_text(
        f"{em('emoji_profile')} <b>User Info</b>\n\n"
        f"• <b>ID:</b> <code>{u[0]}</code>\n"
        f"• <b>Username:</b> @{html.escape(u[1] or 'N/A')}\n"
        f"• <b>Name:</b> {html.escape(u[2] or 'N/A')}\n"
        f"• <b>Balance:</b> <code>${Decimal(str(u[3])):.2f}</code>\n"
        f"• <b>Orders:</b> {ord_cnt}\n"
        f"• <b>Total Deposited:</b> <code>${dep_sum:.2f}</code>\n"
        f"• <b>Pay Later Whitelisted:</b> {'Yes' if u[4] else 'No'}\n"
        f"• <b>Banned:</b> {'Yes' if u[5] else 'No'}",
        parse_mode="HTML",
    )


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    msg_text = update.message.text.partition(" ")[2].strip()
    if not msg_text:
        await update.message.reply_text("Usage: <code>/broadcast Your message here</code>", parse_mode="HTML")
        return

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT telegram_id FROM users WHERE is_banned = FALSE")
            user_ids = [r[0] for r in cur.fetchall()]

    status_msg = await update.message.reply_text(f"{em('emoji_channel')} Broadcasting to {len(user_ids)} users...", parse_mode="HTML")
    sent, failed = 0, 0
    for uid in user_ids:
        try:
            await context.bot.send_message(chat_id=uid, text=msg_text, parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await status_msg.edit_text(
        f"{em('emoji_channel')} Broadcast complete.\n{em('emoji_check')} Sent: <b>{sent}</b>\n{em('emoji_cross')} Failed: <b>{failed}</b>",
        parse_mode="HTML",
    )


async def cmd_errors(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, email, status, last_error FROM netflix_accounts ORDER BY id DESC LIMIT 5"
            )
            rows = cur.fetchall()
    if not rows:
        await update.message.reply_text("No rows in netflix_accounts.")
        return
    lines = [
        f"• <b>#{r[0]}</b> <code>{html.escape(r[1])}</code> [{r[2]}]\n  <code>{html.escape(str(r[3] or 'None'))}</code>"
        for r in rows
    ]
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def cmd_resetstock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE netflix_accounts SET status = 'available', last_error = NULL WHERE status IN ('invalid', 'checking')"
            )
            count = cur.rowcount
        conn.commit()
    await update.message.reply_text(f"{em('emoji_check')} Reset <b>{count}</b> account(s) back to <code>available</code>.", parse_mode="HTML")


async def cmd_adminhelp(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    await update.message.reply_text(
        f"{em('emoji_box')} <b>Admin Commands</b>\n\n"
        "• <code>/dues</code> — View &amp; manage active/overdue Pay Later orders\n"
        "• <code>/allowpaylater &lt;id&gt;</code> — Whitelist a user for Pay Later\n"
        "• <code>/revokepaylater &lt;id&gt;</code> — Remove user from Pay Later whitelist\n"
        "• <code>/addaccount</code> — Add 1 account (Netflix email-only or Disney+)\n"
        "• <code>/addbulk</code> — Add multiple accounts (Netflix email-only or Disney+)\n"
        "• <code>/setqris</code> — Upload Avee &amp; Orla QRIS photos\n"
        "• <code>/checkimap email@domain.com</code> — Check last 2 Netflix From headers in IMAP\n"
        "• <code>/resetpass email@domain.com:BR</code> — Send password reset via proxy\n"
        "• <code>/changepass email@domain.com:BR NewPass</code> — Change password using latest reset link\n"
        "• <code>/bulkchangepass</code> — Set one new password, then paste <code>email:CC</code> lines\n"
        "• <code>/bulkreset</code> — Paste multiple <code>email:CC</code> lines to reset one by one\n"
        "• <code>/stock</code> — View Netflix &amp; Disney+ stock\n"
        "• <code>/renew &lt;email&gt; [days]</code> — Extend buyer's mail access\n"
        f"• <code>/setemojis</code> + up to {len(EMOJI_SETTING_KEYS)} Premium emojis — Save all custom icons\n"
        "• <code>/setemoji &lt;slot/name&gt; &lt;emoji&gt;</code> — Update 1 single custom icon\n"
        "• <code>/setprice 5.00</code> — Set Netflix Monthly price\n"
        "• <code>/setdisneyprice 4.00</code> — Set Disney+ price\n"
        "• <code>/setchannel https://t.me/yourchannel</code> — Set Channel link\n"
        "• <code>/stats</code> — View users, deposits, Pay Later dues &amp; AI/IMAP status\n"
        "• <code>/user &lt;user_id&gt;</code> — Inspect a specific user\n"
        "• <code>/broadcast &lt;text&gt;</code> — Message all users\n"
        "• <code>/errors</code> — View last_error for recent accounts\n"
        "• <code>/resetstock</code> — Reset invalid/checking accounts to available\n"
        "• <code>/addbalance &lt;user_id&gt; &lt;amount&gt;</code> — Credit user wallet",
        parse_mode="HTML",
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("bulk_cp_password", None)
    context.user_data.pop("setqris_target", None)
    context.user_data.pop("qris_mode", None)
    context.user_data.pop("qris_order_id", None)
    context.user_data.pop("pl_bep20_order_id", None)
    await update.message.reply_text("Cancelled.", reply_markup=home_keyboard())
    return ConversationHandler.END


def main() -> None:
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CallbackQueryHandler(bep20_confirm_ok, pattern="^bep20_confirm_ok$"),
            CallbackQueryHandler(deposit_qris_pick, pattern=r"^deposit_qris_(avee|orla)$"),
            CallbackQueryHandler(handle_paylater_qris_pick, pattern=r"^pl_qris_\d+_(avee|orla)$"),
            CallbackQueryHandler(handle_paylater_bep20_pick, pattern=r"^pl_bep20_\d+$"),
            CallbackQueryHandler(menu_mail_lookup, pattern="^menu_mail_lookup$"),
            CallbackQueryHandler(report_pick_account, pattern=r"^report_pick_\d+$"),
            CommandHandler("addaccount", cmd_addaccount_start),
            CommandHandler("addbulk", cmd_addbulk_start),
            CommandHandler("bulkreset", cmd_bulkreset_start),
            CommandHandler("bulkchangepass", cmd_bulkchangepass_start),
            CommandHandler("setqris", cmd_setqris_start),
        ],
        states={
            WAITING_DEPOSIT_TX: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_deposit_tx)],
            WAITING_BULK_ACCOUNTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_addbulk_receive)],
            WAITING_MAIL_LOOKUP: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_mail_lookup)],
            WAITING_ADD_SERVICE: [CallbackQueryHandler(handle_add_service, pattern=r"^addsvc_(netflix|disney)$")],
            WAITING_ADD_STOCK_TYPE: [CallbackQueryHandler(handle_add_stock_type, pattern=r"^addtype_(new|replacement)$")],
            WAITING_ADD_COUNTRY: [CallbackQueryHandler(handle_add_country, pattern=r"^addcountry_(indo|malay)$")],
            WAITING_SINGLE_ACCOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_single_account)],
            WAITING_REPORT_SS: [MessageHandler(filters.PHOTO | (filters.TEXT & ~filters.COMMAND), receive_report_screenshot)],
            WAITING_BULK_RESET: [MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_bulkreset_receive)],
            WAITING_BULK_CHANGEPASS_PW: [MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_bulkchangepass_password)],
            WAITING_BULK_CHANGEPASS_LIST: [MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_bulkchangepass_receive)],
            WAITING_QRIS_PHOTO: [
                CallbackQueryHandler(handle_setqris_pick, pattern=r"^setqris_(avee|orla)$"),
                MessageHandler(filters.PHOTO | (filters.TEXT & ~filters.COMMAND), receive_qris_photo),
            ],
            WAITING_QRIS_SS: [MessageHandler(filters.PHOTO | (filters.TEXT & ~filters.COMMAND), receive_qris_screenshot)],
            WAITING_PAYLATER_TX: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_paylater_tx)],
        },
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("cancel", cmd_cancel),
            CallbackQueryHandler(start, pattern="^back_home$"),
            CallbackQueryHandler(menu_paylater, pattern="^menu_paylater$"),
            CallbackQueryHandler(menu_deposit, pattern="^menu_deposit$"),
        ],
        allow_reentry=True,
    )

    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("dues", cmd_dues))
    app.add_handler(CommandHandler("allowpaylater", cmd_allowpaylater))
    app.add_handler(CommandHandler("revokepaylater", cmd_revokepaylater))
    app.add_handler(CommandHandler("checkimap", cmd_checkimap))
    app.add_handler(CommandHandler("renew", cmd_renew))
    app.add_handler(CommandHandler("resetpass", cmd_resetpass))
    app.add_handler(CommandHandler("changepass", cmd_changepass))
    app.add_handler(CommandHandler("setemojis", cmd_setemojis))
    app.add_handler(CommandHandler("setemoji", cmd_setemoji))
    app.add_handler(CommandHandler("setprice", cmd_setprice))
    app.add_handler(CommandHandler("setdisneyprice", cmd_setdisneyprice))
    app.add_handler(CommandHandler("setchannel", cmd_setchannel))
    app.add_handler(CommandHandler("addbalance", cmd_addbalance))
    app.add_handler(CommandHandler("stock", cmd_stock))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("user", cmd_user))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("errors", cmd_errors))
    app.add_handler(CommandHandler("resetstock", cmd_resetstock))
    app.add_handler(CommandHandler("admin", cmd_adminhelp))

    app.add_handler(CallbackQueryHandler(menu_shop, pattern="^menu_shop$"))
    app.add_handler(CallbackQueryHandler(menu_paylater, pattern="^menu_paylater$"))
    app.add_handler(CallbackQueryHandler(handle_paylater_buy, pattern=r"^pl_buy_(netflix_indo|netflix_malay|disney)$"))
    app.add_handler(CallbackQueryHandler(handle_paylater_admin_decision, pattern=r"^pl_(approve|reject|extend|reset|ban)_\d+$"))
    app.add_handler(CallbackQueryHandler(handle_qris_quick_credit, pattern=r"^qris_(credit_\d+_\d+|reject_\d+)$"))
    app.add_handler(CallbackQueryHandler(menu_profile, pattern="^menu_profile$"))
    app.add_handler(CallbackQueryHandler(menu_orders, pattern="^menu_orders$"))
    app.add_handler(CallbackQueryHandler(menu_report, pattern="^menu_report$"))
    app.add_handler(CallbackQueryHandler(handle_rep_decision, pattern=r"^rep_(yes|no)_\d+$"))
    app.add_handler(CallbackQueryHandler(handle_rep_country_select, pattern=r"^rep_country_\d+_(indo|malay)$"))
    app.add_handler(CallbackQueryHandler(handle_get_code, pattern=r"^get_code_\d+$"))
    app.add_handler(CallbackQueryHandler(menu_deposit, pattern="^menu_deposit$"))
    app.add_handler(CallbackQueryHandler(menu_support, pattern="^menu_support$"))
    app.add_handler(CallbackQueryHandler(deposit_bep20, pattern="^deposit_bep20$"))
    app.add_handler(CallbackQueryHandler(buy_netflix_country, pattern=r"^buy_netflix_(indo|malay)$"))
    app.add_handler(CallbackQueryHandler(buy_disney, pattern="^buy_disney$"))
    app.add_handler(CallbackQueryHandler(start, pattern="^back_home$"))

    # Direct email typing handler (must stay after ConversationHandler)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_direct_email_message))

    if app.job_queue:
        app.job_queue.run_repeating(check_paylater_dues, interval=1800, first=30)

    print("Bot is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
