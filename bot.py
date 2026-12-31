import asyncio
import email as email_lib
from email.header import decode_header
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone, timedelta
import html
import imaplib
import os
import re
from decimal import Decimal
import httpx
import psycopg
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
) = range(1, 12)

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
}


def init_db() -> None:
    with open("schema.sql", "r", encoding="utf-8") as f:
        sql = f.read()
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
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
    """Return (status, detail) where status is 'valid', 'invalid', or 'unknown'."""
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return "unknown", "IMAP not configured"

    target_lower = target_email.strip().lower()
    mail = imaplib.IMAP4_SSL(IMAP_HOST, 993)
    try:
        mail.login(IMAP_EMAIL, IMAP_APP_PASSWORD)
        status, select_data = mail.select("INBOX", readonly=True)
        if status != "OK" or not select_data or not select_data[0]:
            return "unknown", "Inbox unavailable"

        total_msgs = int(select_data[0])
        if total_msgs <= 0:
            return "unknown", "Inbox empty"

        start_id = max(1, total_msgs - lookback_msgs + 1)
        for msg_id in range(total_msgs, start_id - 1, -1):
            ok, msg_data = mail.fetch(str(msg_id).encode(), "(RFC822)")
            if ok != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue

            msg = email_lib.message_from_bytes(msg_data[0][1])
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
            combined = f"{raw_text}\n{raw_html}".lower()

            if target_lower not in recipients and target_lower not in combined:
                continue

            sender = _extract_sender_addr(msg.get("From", ""))
            if sender in VALID_NETFLIX_SENDERS:
                return "valid", f"Matched From: {sender}"
            if sender in INVALID_NETFLIX_SENDERS:
                return "invalid", f"Matched From: {sender}"
            return "unknown", f"Latest Netflix mail From: {sender or 'unknown'}"

        return "unknown", "No matching message in recent INBOX window"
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


def home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [styled_btn("Shop", callback_data="menu_shop", style="primary", emoji_key="emoji_shop")],
        [styled_btn("Get Mail Code / HH", callback_data="menu_mail_lookup", style="primary", emoji_key="emoji_mail")],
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
        f"{em('emoji_shop')} <b>Welcome to the Account Shop</b>\n\n"
        f"{em('emoji_wave')} <b>Hey {name}</b>\n"
        "<i>Premium products. Fast delivery. Best prices.</i>\n\n"
        "<blockquote>"
        f"{em('emoji_shop')} <b>Shop:</b> Netflix (Indo / Malay) &amp; Disney+\n"
        f"{em('emoji_mail')} <b>Get Mail Code / HH:</b> sign-in, reset &amp; household codes\n"
        f"{em('emoji_report')} <b>Report Account:</b> request replacement if wiped/hold\n"
        f"{em('emoji_deposit')} <b>Deposit:</b> add funds\n"
        f"{em('emoji_profile')} <b>My Profile:</b> balance and orders"
        "</blockquote>\n\n"
        "<blockquote>"
        f'{em("emoji_channel")} <b>Channel:</b> <a href="{channel_url}">Join Channel</a>'
        "</blockquote>\n\n"
        f'Terms of Service: <a href="{tos_url}">Read here</a>\n\n'
        f"{em('emoji_netflix')} <b>Made By:</b> @mizu221\n"
        f"{em('emoji_wallet')} <b>Wallet Balance:</b> <code>${balance:.2f} USD</code>\n\n"
        "<i>Choose an option below to continue.</i>"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    balance = ensure_user(user)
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
                    clean_pwd = password.split("|", 1)[0].strip()
                    assigned = {"id": acc_id, "email": email, "password": clean_pwd}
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
        await status_msg.edit_text(
            f"{em('emoji_check')} <b>Replacement Account Delivered!</b>\n\n"
            f"{em('emoji_globe')} Country: <b>{country_label(country)}</b>\n"
            f"{em('emoji_mail')} Email: <code>{html.escape(assigned['email'])}</code>\n"
            f"{em('emoji_key')} Password: <code>{html.escape(assigned['password'])}</code>\n"
            f"{em('emoji_lock')} Mail Access: <b>30 Days</b> (Sign-In, Verification, HH &amp; Reset)\n\n"
            "<i>Tap below anytime to fetch codes/links for this replacement account.</i>",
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
                f"Country: <b>{country_label(country)}</b>\n"
                f"Account: <code>{html.escape(assigned['email'])}</code>"
            ),
            parse_mode="HTML",
        )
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


async def menu_mail_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    text = (
        f"{em('emoji_mail')} <b>Email Access — Get Code / Link</b>\n\n"
        "Type and send the <b>account email</b> you purchased (e.g. <code>rex867@gmail.com</code>).\n\n"
        "Supported automatically (Netflix &amp; Disney+):\n"
        f"• {em('emoji_lock')} Sign-In Code\n"
        f"• {em('emoji_check')} Verification Code\n"
        f"• {em('emoji_house')} Household / Temporary Access Link\n"
        f"• {em('emoji_key')} Password Reset Link\n\n"
        "<i>Email access is active for 30 days from purchase (renewable via admin).</i>"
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
                f"{em('emoji_cross')} <b>Email Access Expired</b>\n\n"
                f"Your 30-day mail access for <code>{html.escape(acc_email)}</code> expired on "
                f"<b>{exp_dt.strftime('%Y-%m-%d')}</b>.\n"
                f"Contact <b>@{html.escape(ADMIN_USERNAME)}</b> to renew your account &amp; mail access.",
                parse_mode="HTML",
                reply_markup=back_home_keyboard(),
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


async def menu_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    balance = ensure_user(user)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM orders WHERE telegram_id = %s", (user.id,))
            order_count = cur.fetchone()[0]

    text = (
        f"{em('emoji_profile')} <b>My Profile</b>\n\n"
        f"• <b>Name:</b> {html.escape(user.full_name)}\n"
        f"• <b>Telegram ID:</b> <code>{user.id}</code>\n"
        f"• <b>Wallet Balance:</b> <code>${balance:.2f} USD</code>\n"
        f"• <b>Total Orders:</b> <b>{order_count}</b>"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("My Orders & Mail Access", callback_data="menu_orders", style="primary", emoji_key="emoji_box")],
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
        "Need help with a deposit, order, renewal, or account issue?\n"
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
        "✨ <b>Disney+ (Email + OTP / Reset)</b>\n"
        "<blockquote>"
        f"• <b>Price:</b> <code>${dp_price:.2f} USD</code>\n"
        f"• <b>Stock:</b> <code>{disney_stock}</code>\n"
        "• <b>Includes:</b> 30-day Mail Access (login &amp; reset code via bot)"
        "</blockquote>\n\n"
        f"• <b>Your Wallet:</b> <code>${balance:.2f} USD</code>\n\n"
        "Choose a product below to buy:"
    )
    keyboard = InlineKeyboardMarkup([
        [
            styled_btn(f"🇮🇩 Buy Indo (${nf_price:.2f})", callback_data="buy_netflix_indo", style="primary", emoji_key="emoji_netflix"),
            styled_btn(f"🇲🇾 Buy Malay (${nf_price:.2f})", callback_data="buy_netflix_malay", style="primary", emoji_key="emoji_netflix"),
        ],
        [
            styled_btn(f"✨ Buy Disney+ (${dp_price:.2f})", callback_data="buy_disney", style="primary"),
        ],
        [styled_btn("Deposit via BEP20", callback_data="deposit_bep20", style="success", emoji_key="emoji_deposit")],
        [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


async def menu_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    balance = get_balance(query.from_user.id)

    text = (
        f"{em('emoji_deposit')} <b>Deposit to Wallet</b>\n\n"
        f"Current Balance: <b>${balance:.2f} USD</b>\n\n"
        "Choose a deposit method:"
    )
    keyboard = InlineKeyboardMarkup([
        [
            styled_btn("BEP20 (Auto Tx)", callback_data="deposit_bep20", style="primary", emoji_key="emoji_wallet"),
            styled_btn("🇮🇩 QRIS", callback_data="deposit_qris", style="success"),
        ],
        [styled_btn("Back to Menu", callback_data="back_home", emoji_key="emoji_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    return ConversationHandler.END


async def deposit_qris(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    caption = (
        "🇮🇩 <b>QRIS Deposit</b>\n\n"
        "1. Scan the QRIS code and pay your desired amount.\n"
        "2. Tap below to notify admin so your wallet balance can be credited."
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("I Sent QRIS Payment", callback_data="qris_deposit_done", style="success", emoji_key="emoji_check")],
        [styled_btn("Back", callback_data="menu_deposit", emoji_key="emoji_back")],
    ])
    if QRIS_IMAGE_URL:
        await query.message.reply_photo(photo=QRIS_IMAGE_URL, caption=caption, parse_mode="HTML", reply_markup=keyboard)
    else:
        await query.edit_message_text(caption, parse_mode="HTML", reply_markup=keyboard)
    return ConversationHandler.END


async def qris_deposit_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Notified admin!")
    user = query.from_user
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            f"{em('emoji_deposit')} <b>QRIS Deposit Claim</b>\n"
            f"User: {html.escape(user.full_name)} (@{html.escape(user.username or 'N/A')}, ID: <code>{user.id}</code>)\n"
            f"Credit wallet with command: <code>/addbalance {user.id} 5.00</code>"
        ),
        parse_mode="HTML",
    )
    await query.message.reply_text(f"{em('emoji_check')} Admin notified! Your wallet balance will be updated shortly.", parse_mode="HTML")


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
                [styled_btn("Deposit via BEP20", callback_data="deposit_bep20", style="success", emoji_key="emoji_deposit")],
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
            "✨ <b>Disney+ Account Delivered!</b>\n\n"
            f"{em('emoji_mail')} Email: <code>{html.escape(assigned_account['email'])}</code>\n"
            f"{em('emoji_key')} Login / Reset: <i>Use the email on Disney+, then tap below for your code or reset link.</i>\n"
            f"{em('emoji_lock')} Mail Access: <b>30 Days</b>\n\n"
            "<i>You can also use 'Get Mail Code / HH' on the main menu anytime.</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Get Code / Reset Link", callback_data=f"get_code_{assigned_account['id']}", style="primary", emoji_key="emoji_lock")],
                [styled_btn("Main Menu", callback_data="back_home", style="success", emoji_key="emoji_back")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                "✨ <b>Disney+ Sold</b>\n"
                f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
                f"Account: <code>{html.escape(assigned_account['email'])}</code>\n"
                f"Paid: <code>${price:.2f} USD</code> (Wallet)"
            ),
            parse_mode="HTML",
        )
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
                [styled_btn("Deposit via BEP20", callback_data="deposit_bep20", style="success", emoji_key="emoji_deposit")],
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
                    assigned_account = {"id": acc_id, "email": email, "password": clean_password}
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
            f"{em('emoji_globe')} Country: <b>{country_label(country)}</b>\n"
            f"{em('emoji_mail')} Email: <code>{html.escape(assigned_account['email'])}</code>\n"
            f"{pwd_line}"
            f"{em('emoji_lock')} Mail Access: <b>30 Days</b> (Sign-In, Verification, HH &amp; Reset)\n\n"
            "<i>Tap below or use 'Get Mail Code / HH' on the main menu anytime.</i>",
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
                f"Account: <code>{html.escape(assigned_account['email'])}</code>\n"
                f"Paid: <code>${price:.2f} USD</code> (Wallet)"
            ),
            parse_mode="HTML",
        )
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
                styled_btn("Disney+ (Email only)", callback_data="addsvc_disney", style="success"),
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
                styled_btn("Disney+ (Email only)", callback_data="addsvc_disney", style="success"),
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
                "✨ Adding to <b>DISNEY+ (Email Only)</b>\n\n"
                "Send the email address (e.g. <code>user@example.com</code>), or /cancel:",
                parse_mode="HTML",
            )
            return WAITING_SINGLE_ACCOUNT

        await query.edit_message_text(
            "✨ Adding Bulk to <b>DISNEY+ (Email Only)</b>\n\n"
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


async def cmd_checkimap(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text("Usage: <code>/checkimap email@domain.com</code>", parse_mode="HTML")
        return

    target_email = context.args[0].strip().lower()
    checking = await update.message.reply_text(
        f"{em('emoji_refresh')} Checking latest Netflix email header for <code>{html.escape(target_email)}</code>...",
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
        await update.message.reply_text(
            "Usage: <code>/resetpass email@domain.com:BR</code>",
            parse_mode="HTML",
        )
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
        ok, msg = await asyncio.wait_for(
            trigger_netflix_reset_sync(target_email, country_code),
            timeout=60.0,
        )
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
        await update.message.reply_text(
            f"{em('emoji_warn')} Session expired. Run /bulkchangepass again.",
            parse_mode="HTML",
        )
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

        if idx < len(jobs):
            await asyncio.sleep(2.5)

    context.user_data.pop("bulk_cp_password", None)

    changed_block = "\n".join(f"• <code>{c}</code>" for c in changed) or "<i>None</i>"
    failed_block = "\n".join(f"• {f}" for f in failed) or "<i>None</i>"

    summary = (
        f"{em('emoji_check')} <b>Bulk Password Change Complete</b> "
        f"(Changed: <b>{len(changed)}</b> | Failed: <b>{len(failed)}</b>)\n"
        f"New Password: <code>{html.escape(new_password)}</code>\n\n"
        f"<b>Changed:</b>\n{changed_block}\n\n"
        f"<b>Not Changed / Failed:</b>\n{failed_block}"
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
            ok, msg = await asyncio.wait_for(
                trigger_netflix_reset_sync(target_email, cc),
                timeout=60.0,
            )
        except asyncio.TimeoutError:
            ok, msg = False, "Timed out after 60s"
        except Exception as exc:
            ok, msg = False, str(exc)

        if ok:
            sent.append(f"{html.escape(target_email)} ({html.escape(cc)})")
        else:
            short_reason = re.sub(r"<[^>]+>", "", msg).strip()[:100]
            failed.append(f"{html.escape(target_email)} ({html.escape(cc)}) — {html.escape(short_reason)}")

        if idx < len(jobs):
            await asyncio.sleep(2.5)

    sent_block = "\n".join(f"• <code>{s}</code>" for s in sent) or "<i>None</i>"
    failed_block = "\n".join(f"• {f}" for f in failed) or "<i>None</i>"

    summary = (
        f"{em('emoji_check')} <b>Bulk Reset Complete</b> "
        f"(Sent: <b>{len(sent)}</b> | Failed: <b>{len(failed)}</b>)\n\n"
        f"<b>Sent:</b>\n{sent_block}\n\n"
        f"<b>Not Sent / Failed:</b>\n{failed_block}"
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
                SET access_expires_at = GREATEST(COALESCE(access_expires_at, NOW()), NOW()) + (%s || ' days')::INTERVAL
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
            "Send <code>/setemojis</code> with up to 20 Telegram Premium emojis in one message (or reply to a message with them).\n\n"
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
    await update.message.reply_text(
        f"{em('emoji_box')} <b>Bot Statistics</b>\n\n"
        f"• <b>Total Users:</b> {user_count}\n"
        f"• <b>User Wallet Balances:</b> <code>${Decimal(str(total_wallet)):.2f}</code>\n"
        f"• <b>Total Deposits:</b> {dep_count} (<code>${Decimal(str(total_dep)):.2f}</code>)\n"
        f"• <b>Total Orders:</b> {ord_count} (<code>${Decimal(str(total_rev)):.2f}</code>)\n"
        f"• <b>Pending Replacements:</b> {pending_reps}\n"
        f"• <b>IMAP Configured:</b> {em('emoji_check') + ' Yes' if (IMAP_EMAIL and IMAP_APP_PASSWORD) else em('emoji_cross') + ' No'}",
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
                "SELECT telegram_id, username, full_name, balance_usd FROM users WHERE telegram_id = %s",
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
        f"• <b>Total Deposited:</b> <code>${dep_sum:.2f}</code>",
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
            cur.execute("SELECT telegram_id FROM users")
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
        "• <code>/addaccount</code> — Add 1 account (Netflix email-only or Disney+)\n"
        "• <code>/addbulk</code> — Add multiple accounts (Netflix email-only or Disney+)\n"
        "• <code>/checkimap email@domain.com</code> — Check latest Netflix From header in IMAP\n"
        "• <code>/resetpass email@domain.com:BR</code> — Send password reset via proxy\n"
        "• <code>/changepass email@domain.com:BR NewPass</code> — Change password using latest reset link\n"
        "• <code>/bulkchangepass</code> — Set one new password, then paste <code>email:CC</code> lines\n"
        "• <code>/bulkreset</code> — Paste multiple <code>email:CC</code> lines to reset one by one\n"
        "• <code>/stock</code> — View Netflix &amp; Disney+ stock\n"
        "• <code>/renew &lt;email&gt; [days]</code> — Extend buyer's mail access\n"
        "• <code>/setemojis</code> + up to 20 Premium emojis — Save all custom icons\n"
        "• <code>/setprice 5.00</code> — Set Netflix Monthly price\n"
        "• <code>/setdisneyprice 4.00</code> — Set Disney+ price\n"
        "• <code>/setchannel https://t.me/yourchannel</code> — Set Channel link\n"
        "• <code>/stats</code> — View users, deposits, orders &amp; IMAP status\n"
        "• <code>/user &lt;user_id&gt;</code> — Inspect a specific user\n"
        "• <code>/broadcast &lt;text&gt;</code> — Message all users\n"
        "• <code>/errors</code> — View last_error for recent accounts\n"
        "• <code>/resetstock</code> — Reset invalid/checking accounts to available\n"
        "• <code>/addbalance &lt;user_id&gt; &lt;amount&gt;</code> — Credit user wallet",
        parse_mode="HTML",
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("bulk_cp_password", None)
    await update.message.reply_text("Cancelled.", reply_markup=home_keyboard())
    return ConversationHandler.END


def main() -> None:
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CallbackQueryHandler(bep20_confirm_ok, pattern="^bep20_confirm_ok$"),
            CallbackQueryHandler(menu_mail_lookup, pattern="^menu_mail_lookup$"),
            CallbackQueryHandler(report_pick_account, pattern=r"^report_pick_\d+$"),
            CommandHandler("addaccount", cmd_addaccount_start),
            CommandHandler("addbulk", cmd_addbulk_start),
            CommandHandler("bulkreset", cmd_bulkreset_start),
            CommandHandler("bulkchangepass", cmd_bulkchangepass_start),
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
        },
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("cancel", cmd_cancel),
            CallbackQueryHandler(start, pattern="^back_home$"),
        ],
        allow_reentry=True,
    )

    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("checkimap", cmd_checkimap))
    app.add_handler(CommandHandler("renew", cmd_renew))
    app.add_handler(CommandHandler("resetpass", cmd_resetpass))
    app.add_handler(CommandHandler("changepass", cmd_changepass))
    app.add_handler(CommandHandler("setemojis", cmd_setemojis))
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
    app.add_handler(CallbackQueryHandler(menu_profile, pattern="^menu_profile$"))
    app.add_handler(CallbackQueryHandler(menu_orders, pattern="^menu_orders$"))
    app.add_handler(CallbackQueryHandler(menu_report, pattern="^menu_report$"))
    app.add_handler(CallbackQueryHandler(handle_rep_decision, pattern=r"^rep_(yes|no)_\d+$"))
    app.add_handler(CallbackQueryHandler(handle_rep_country_select, pattern=r"^rep_country_\d+_(indo|malay)$"))
    app.add_handler(CallbackQueryHandler(handle_get_code, pattern=r"^get_code_\d+$"))
    app.add_handler(CallbackQueryHandler(menu_deposit, pattern="^menu_deposit$"))
    app.add_handler(CallbackQueryHandler(menu_support, pattern="^menu_support$"))
    app.add_handler(CallbackQueryHandler(deposit_bep20, pattern="^deposit_bep20$"))
    app.add_handler(CallbackQueryHandler(deposit_qris, pattern="^deposit_qris$"))
    app.add_handler(CallbackQueryHandler(qris_deposit_done, pattern="^qris_deposit_done$"))
    app.add_handler(CallbackQueryHandler(buy_netflix_country, pattern=r"^buy_netflix_(indo|malay)$"))
    app.add_handler(CallbackQueryHandler(buy_disney, pattern="^buy_disney$"))
    app.add_handler(CallbackQueryHandler(start, pattern="^back_home$"))

    print("Bot is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
