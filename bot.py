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
DEFAULT_CHANNEL_URL = os.environ.get("CHANNEL_URL", "https://t.me/your_channel")
TOS_URL = os.environ.get("TOS_URL", "https://example.com/tos")
BEP20_WALLET = os.environ.get("BEP20_WALLET", "0xYourBEP20WalletAddressHere").lower()
QRIS_IMAGE_URL = os.environ.get("QRIS_IMAGE_URL", "")
BSC_RPC_URL = os.environ.get("BSC_RPC_URL", "https://bsc-dataseed.binance.org/")

# IMAP Settings for Gmail (use a Google App Password, not your main password)
IMAP_HOST = os.environ.get("IMAP_HOST", "imap.gmail.com").strip()
IMAP_EMAIL = os.environ.get("IMAP_EMAIL", "").strip()
IMAP_APP_PASSWORD = os.environ.get("IMAP_APP_PASSWORD", "").strip()

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
KNOWN_TOKENS = {
    "0x55d398326f99059ff775485246999027b3197955": ("USDT", 18, True),
    "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d": ("USDC", 18, True),
}

WAITING_DEPOSIT_TX, WAITING_BULK_ACCOUNTS, WAITING_MAIL_LOOKUP = 1, 2, 3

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
]


def init_db() -> None:
    with open("schema.sql", "r", encoding="utf-8") as f:
        sql = f.read()
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            # Auto-add 30-day email access expiry column if not present
            cur.execute(
                """
                ALTER TABLE netflix_accounts
                ADD COLUMN IF NOT EXISTS access_expires_at TIMESTAMPTZ
                """
            )
            # Backfill existing sold accounts that don't have an expiry yet
            cur.execute(
                """
                UPDATE netflix_accounts
                SET access_expires_at = COALESCE(sold_at, NOW()) + INTERVAL '30 days'
                WHERE status = 'sold' AND access_expires_at IS NULL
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
        conn.commit()


def is_admin(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id == ADMIN_CHAT_ID)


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


def tg_emoji(emoji_id: str, fallback: str) -> str:
    if emoji_id:
        return f'<tg-emoji emoji-id="{html.escape(emoji_id)}">{fallback}</tg-emoji>'
    return fallback


def styled_btn(
    text: str,
    *,
    callback_data: str | None = None,
    url: str | None = None,
    style: str | None = None,
    icon_emoji_id: str = "",
) -> InlineKeyboardButton:
    extra: dict[str, str] = {}
    if style:
        extra["style"] = style  # "primary" (blue), "success" (green), "danger" (red)
    if icon_emoji_id:
        extra["icon_custom_emoji_id"] = icon_emoji_id

    kwargs: dict = {"text": text}
    if callback_data:
        kwargs["callback_data"] = callback_data
    if url:
        kwargs["url"] = url
    if extra:
        kwargs["api_kwargs"] = extra
    return InlineKeyboardButton(**kwargs)


def get_account_price_usd() -> Decimal:
    return Decimal(get_setting("account_price_usd", "5.00"))


def set_account_price_usd(price: Decimal) -> None:
    set_setting("account_price_usd", str(price))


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


def add_single_account(email: str, password: str) -> tuple[bool, str]:
    email = email.strip().lower()
    password = password.strip()
    if "@" not in email or not password:
        return False, f"Invalid format: <code>{html.escape(email)}:{html.escape(password)}</code>"
    try:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO netflix_accounts (email, password, status)
                    VALUES (%s, %s, 'available')
                    ON CONFLICT (email) DO NOTHING
                    RETURNING id
                    """,
                    (email, password),
                )
                inserted = cur.fetchone()
            conn.commit()
        if not inserted:
            return False, f"Already in DB: <code>{html.escape(email)}</code>"
        return True, f"Added <code>{html.escape(email)}</code>"
    except Exception as e:
        return False, f"DB error for <code>{html.escape(email)}</code>: {html.escape(str(e))}"


# --- UNIVERSAL IMAP FILTER (SIGN-IN, VERIFICATION, PASSWORD RESET, HOUSEHOLD) ---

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


def _extract_email_body(msg) -> str:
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
    return "\n".join(text_parts) + "\n" + "\n".join(html_parts)


def fetch_netflix_mail_sync(target_email: str, max_age_minutes: int = 20) -> tuple[bool, str, str]:
    """
    Returns (ok, category_label, formatted_html_message).
    Checks forwarded/catch-all emails in main Gmail IMAP for:
    - Household / Temporary Access / Travel verification links
    - Password Reset links
    - Sign-In / Verification codes (4-6 digits)
    """
    if not IMAP_EMAIL or not IMAP_APP_PASSWORD:
        return False, "Not Configured", "IMAP is not configured by the admin yet."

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

            # Check timestamp first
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

            # Check recipient headers (direct, Gmail forwarding, or custom domain catch-all)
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

            body = _extract_email_body(msg)
            body_lower = body.lower()

            # Must be related to Netflix and match target email (in headers or forwarded body)
            if "netflix" not in from_hdr and "netflix" not in subject_lower and "netflix.com" not in body_lower:
                continue
            if target_lower not in recipients and target_lower not in body_lower:
                continue

            plain = re.sub(r"<[^>]+>", " ", body)
            plain = " ".join(plain.split())

            # 1. Household / Temporary Access / Travel Verification Link
            hh_match = re.search(
                r"https://www\.netflix\.com/(?:account/travel/verify|account/update-primary-location|household)[^\s\"'<>]+",
                body,
                re.IGNORECASE,
            )
            if hh_match:
                clean_link = html.unescape(hh_match.group(0))
                mail.logout()
                return True, "Household / Travel Link", (
                    f"🏠 <b>Netflix Household / Access Link</b>\n"
                    f"📧 Account: <code>{html.escape(target_email)}</code>\n"
                    f"<i>Subject: {html.escape(subject)}</i>\n\n"
                    f'<a href="{html.escape(clean_link, quote=True)}">Tap here to approve / get code</a>'
                )

            # 2. Password Reset Link
            reset_match = re.search(
                r"https://www\.netflix\.com/(?:password|LoginHelp)[^\s\"'<>]+",
                body,
                re.IGNORECASE,
            )
            if reset_match or "reset" in subject_lower or "password" in subject_lower:
                if reset_match:
                    clean_link = html.unescape(reset_match.group(0))
                    mail.logout()
                    return True, "Password Reset Link", (
                        f"🔑 <b>Netflix Password Reset Link</b>\n"
                        f"📧 Account: <code>{html.escape(target_email)}</code>\n"
                        f"<i>Subject: {html.escape(subject)}</i>\n\n"
                        f'<a href="{html.escape(clean_link, quote=True)}">Tap here to reset password</a>'
                    )

            # 3. Sign-In Code / Verification Code (4 to 6 digits)
            code_match = re.search(
                r"(?:code|sign-in|sign in|verify|verification|passcode|one-time)[^0-9]{0,50}\b(\d{4,6})\b",
                plain,
                re.IGNORECASE,
            )
            if not code_match:
                code_match = re.search(r"\b(\d{4})\b", plain)
            if code_match:
                code = code_match.group(1)
                mail.logout()
                return True, "Sign-In / Verification Code", (
                    f"🔐 <b>Netflix Sign-In / Verification Code</b>\n"
                    f"📧 Account: <code>{html.escape(target_email)}</code>\n"
                    f"<i>Subject: {html.escape(subject)}</i>\n\n"
                    f"Code: <code>{code}</code>"
                )

        mail.logout()
        return False, "Not Found", (
            f"⏳ No recent Netflix code or link found for <code>{html.escape(target_email)}</code> "
            f"in the last {max_age_minutes} minutes.\n\n"
            "Request the code/link on Netflix, wait 10–15 seconds, and try again."
        )
    except Exception as e:
        return False, "IMAP Error", f"⚠️ IMAP check failed: {html.escape(str(e))}"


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
    shop_id = get_emoji_id("emoji_shop")
    prof_id = get_emoji_id("emoji_profile")
    dep_id = get_emoji_id("emoji_deposit")
    sup_id = get_emoji_id("emoji_support")

    return InlineKeyboardMarkup([
        [
            styled_btn(
                "Shop" if shop_id else "🛍 Shop",
                callback_data="menu_shop",
                style="primary",
                icon_emoji_id=shop_id,
            )
        ],
        [
            styled_btn(
                "📧 Get Mail Code / HH",
                callback_data="menu_mail_lookup",
                style="primary",
            )
        ],
        [
            styled_btn(
                "My Profile" if prof_id else "👤 My Profile",
                callback_data="menu_profile",
                style="success",
                icon_emoji_id=prof_id,
            ),
            styled_btn(
                "Deposit" if dep_id else "💰 Deposit",
                callback_data="menu_deposit",
                style="success",
                icon_emoji_id=dep_id,
            ),
        ],
        [
            styled_btn(
                "Support" if sup_id else "🆘 Support",
                callback_data="menu_support",
                style="success",
                icon_emoji_id=sup_id,
            )
        ],
    ])


def back_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [styled_btn("⬅️ Main Menu", callback_data="back_home", style="success")]
    ])


def build_home_text(user, balance: Decimal) -> str:
    name = html.escape(user.first_name or "there")
    channel_url = html.escape(get_channel_url(), quote=True)
    tos_url = html.escape(TOS_URL, quote=True)

    shop_ic = tg_emoji(get_emoji_id("emoji_shop"), "🛍")
    dep_ic = tg_emoji(get_emoji_id("emoji_deposit"), "💰")
    prof_ic = tg_emoji(get_emoji_id("emoji_profile"), "👤")
    chan_ic = tg_emoji(get_emoji_id("emoji_channel"), "📣")
    nf_ic = tg_emoji(get_emoji_id("emoji_netflix"), "🎬")
    wave_ic = tg_emoji(get_emoji_id("emoji_wave"), "👋")
    wallet_ic = tg_emoji(get_emoji_id("emoji_wallet"), "💳")

    return (
        f"{shop_ic} <b>Welcome to the Account Shop</b>\n\n"
        f"{wave_ic} <b>Hey {name}</b>\n"
        "<i>Premium products. Fast delivery. Best prices.</i>\n\n"
        "<blockquote>"
        f"{shop_ic} <b>Shop:</b> browse and buy\n"
        "📧 <b>Get Mail Code / HH:</b> sign-in, reset &amp; household codes\n"
        f"{dep_ic} <b>Deposit:</b> add funds\n"
        f"{prof_ic} <b>My Profile:</b> balance and orders"
        "</blockquote>\n\n"
        "<blockquote>"
        f'{chan_ic} <b>Channel:</b> <a href="{channel_url}">Join Channel</a>'
        "</blockquote>\n\n"
        f'Terms of Service: <a href="{tos_url}">Read here</a>\n\n'
        f"{nf_ic} <b>Made By:</b> @mizu221\n"
        f"{wallet_ic} <b>Wallet Balance:</b> <code>${balance:.2f} USD</code>\n\n"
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


async def menu_mail_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    text = (
        "📧 <b>Email Access — Get Code / Link</b>\n\n"
        "Type and send the <b>account email</b> you purchased (e.g. <code>rex867@gmail.com</code>).\n\n"
        "Supported automatically:\n"
        "• 🔐 Sign-In Code\n"
        "• ✅ Verification Code\n"
        "• 🏠 Household / Temporary Access Link\n"
        "• 🔑 Password Reset Link\n\n"
        "<i>Email access is active for 30 days from purchase (renewable via admin).</i>"
    )
    keyboard = InlineKeyboardMarkup([[styled_btn("❌ Cancel", callback_data="back_home", style="danger")]])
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
                f"⛔ <b>Email Access Expired</b>\n\n"
                f"Your 30-day mail access for <code>{html.escape(acc_email)}</code> expired on "
                f"<b>{exp_dt.strftime('%Y-%m-%d')}</b>.\n"
                f"Contact <b>@{html.escape(ADMIN_USERNAME)}</b> to renew your account &amp; mail access.",
                parse_mode="HTML",
                reply_markup=back_home_keyboard(),
            )
            return

    checking = await reply_target.reply_text(
        f"🔍 Checking inbox for <code>{html.escape(acc_email)}</code>...",
        parse_mode="HTML",
    )

    try:
        ok, category, result_msg = await asyncio.wait_for(
            asyncio.to_thread(fetch_netflix_mail_sync, acc_email, 20),
            timeout=25.0,
        )
    except asyncio.TimeoutError:
        ok, category, result_msg = False, "Timeout", "⏳ Inbox check timed out. Please try again in a few seconds."

    await checking.edit_text(
        result_msg,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([
            [styled_btn("🔄 Check Again", callback_data=f"get_code_{acc_id}", style="primary")],
            [styled_btn("⬅️ Main Menu", callback_data="back_home")],
        ]),
    )

    # Notify admin on the same bot
    try:
        status_icon = "✅" if ok else "⚠️"
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"📬 <b>Mail Access Request</b>\n"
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
            "⚠️ Please send a valid email address (e.g. <code>rex867@gmail.com</code>) or /cancel.",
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
            f"❌ <code>{html.escape(typed_email)}</code> was not found in your purchased accounts.\n"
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
        await query.message.reply_text("❌ Account not found or does not belong to you.")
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

    prof_ic = tg_emoji(get_emoji_id("emoji_profile"), "👤")
    dep_id = get_emoji_id("emoji_deposit")
    text = (
        f"{prof_ic} <b>My Profile</b>\n\n"
        f"• <b>Name:</b> {html.escape(user.full_name)}\n"
        f"• <b>Telegram ID:</b> <code>{user.id}</code>\n"
        f"• <b>Wallet Balance:</b> <code>${balance:.2f} USD</code>\n"
        f"• <b>Total Orders:</b> <b>{order_count}</b>"
    )
    keyboard = InlineKeyboardMarkup([
        [styled_btn("📦 My Orders & Mail Access", callback_data="menu_orders", style="primary")],
        [
            styled_btn(
                "Deposit Funds" if dep_id else "💰 Deposit Funds",
                callback_data="menu_deposit",
                style="success",
                icon_emoji_id=dep_id,
            )
        ],
        [styled_btn("⬅️ Back to Menu", callback_data="back_home")],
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
                SELECT o.id, o.product_name, o.amount_usd, a.id, a.email, a.password, a.access_expires_at
                FROM orders o
                JOIN netflix_accounts a ON o.account_id = a.id
                WHERE o.telegram_id = %s
                ORDER BY o.id DESC
                LIMIT 5
                """,
                (user.id,),
            )
            rows = cur.fetchall()

    if not rows:
        await query.edit_message_text(
            "📦 <b>My Orders</b>\n\nYou haven't placed any orders yet.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("🛍 Go to Shop", callback_data="menu_shop", style="primary")],
                [styled_btn("⬅️ Back to Profile", callback_data="menu_profile")],
            ]),
        )
        return

    now = datetime.now(timezone.utc)
    lines = ["📦 <b>Your Recent Orders</b>\n"]
    buttons = []
    for order_id, prod_name, amt, acc_id, acc_email, raw_pwd, exp_at in rows:
        clean_pwd = raw_pwd.split("|", 1)[0].strip()
        exp_str = "Active"
        if exp_at:
            exp_dt = exp_at if exp_at.tzinfo else exp_at.replace(tzinfo=timezone.utc)
            if exp_dt < now:
                exp_str = f"Expired ({exp_dt.strftime('%Y-%m-%d')})"
            else:
                days_left = max(0, (exp_dt - now).days)
                exp_str = f"{days_left}d left (until {exp_dt.strftime('%Y-%m-%d')})"

        lines.append(
            f"• <b>#{order_id}</b> — {html.escape(prod_name)} (<code>${Decimal(str(amt)):.2f}</code>)\n"
            f"  📧 <code>{html.escape(acc_email)}</code>\n"
            f"  🔑 <code>{html.escape(clean_pwd)}</code>\n"
            f"  ⏳ Mail Access: <b>{exp_str}</b>\n"
        )
        buttons.append([
            styled_btn(
                f"🔐 Get Code: {acc_email[:22]}",
                callback_data=f"get_code_{acc_id}",
                style="primary",
            )
        ])

    buttons.append([styled_btn("⬅️ Back to Profile", callback_data="menu_profile")])
    await query.edit_message_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def menu_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    sup_id = get_emoji_id("emoji_support")
    sup_ic = tg_emoji(sup_id, "🆘")
    text = (
        f"{sup_ic} <b>Customer Support</b>\n\n"
        "Need help with a deposit, order, renewal, or account issue?\n"
        f"Contact our admin directly: <b>@{html.escape(ADMIN_USERNAME)}</b>"
    )
    keyboard = InlineKeyboardMarkup([
        [
            styled_btn(
                f"Contact @{ADMIN_USERNAME}",
                url=f"https://t.me/{ADMIN_USERNAME}",
                style="success",
                icon_emoji_id=sup_id,
            )
        ],
        [styled_btn("⬅️ Back to Menu", callback_data="back_home")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


async def menu_shop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    price = get_account_price_usd()
    balance = get_balance(query.from_user.id)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM netflix_accounts WHERE status = 'available'")
            avail = cur.fetchone()[0]

    shop_ic = tg_emoji(get_emoji_id("emoji_shop"), "🛍")
    nf_id = get_emoji_id("emoji_netflix")
    dep_id = get_emoji_id("emoji_deposit")
    nf_ic = tg_emoji(nf_id, "🎬")
    text = (
        f"{shop_ic} <b>Shop — Available Products</b>\n\n"
        f"{nf_ic} <b>Netflix Monthly</b>\n"
        "<blockquote>"
        f"• <b>Price:</b> <code>${price:.2f} USD</code>\n"
        f"• <b>In Stock:</b> <code>{avail}</code>\n"
        "• <b>Includes:</b> 30-day Mail Access (Sign-In, HH, Reset)\n"
        f"• <b>Your Wallet:</b> <code>${balance:.2f} USD</code>"
        "</blockquote>\n\n"
        "Tap below to buy using your wallet balance:"
    )
    keyboard = InlineKeyboardMarkup([
        [
            styled_btn(
                f"Buy Netflix Monthly (${price:.2f})",
                callback_data="buy_netflix_monthly",
                style="primary",
                icon_emoji_id=nf_id,
            )
        ],
        [
            styled_btn(
                "Deposit via BEP20",
                callback_data="deposit_bep20",
                style="success",
                icon_emoji_id=dep_id,
            )
        ],
        [styled_btn("⬅️ Back to Menu", callback_data="back_home")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


async def menu_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    balance = get_balance(query.from_user.id)

    dep_ic = tg_emoji(get_emoji_id("emoji_deposit"), "💰")
    text = (
        f"{dep_ic} <b>Deposit to Wallet</b>\n\n"
        f"Current Balance: <b>${balance:.2f} USD</b>\n\n"
        "Choose a deposit method:"
    )
    keyboard = InlineKeyboardMarkup([
        [
            styled_btn("🪙 BEP20 (Auto Tx Check)", callback_data="deposit_bep20", style="primary"),
            styled_btn("🇮🇩 QRIS", callback_data="deposit_qris", style="success"),
        ],
        [styled_btn("⬅️ Back to Menu", callback_data="back_home")],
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
        [styled_btn("✅ I Sent QRIS Payment", callback_data="qris_deposit_done", style="success")],
        [styled_btn("⬅️ Back", callback_data="menu_deposit")],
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
            "🔔 <b>QRIS Deposit Claim</b>\n"
            f"User: {html.escape(user.full_name)} (@{html.escape(user.username or 'N/A')}, ID: <code>{user.id}</code>)\n"
            f"Credit wallet with command: <code>/addbalance {user.id} 5.00</code>"
        ),
        parse_mode="HTML",
    )
    await query.message.reply_text("✅ Admin notified! Your wallet balance will be updated shortly.")


async def deposit_bep20(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    warn_ic = tg_emoji(get_emoji_id("emoji_warn"), "⚠️")
    dep_ic = tg_emoji(get_emoji_id("emoji_deposit"), "💰")
    check_ic = tg_emoji(get_emoji_id("emoji_check"), "✅")
    check_id = get_emoji_id("emoji_check")

    text = (
        f"{warn_ic} <b>Exact amount confirmation</b>\n\n"
        "<blockquote>"
        f"{dep_ic} <b>Deposit</b>\n"
        "• <b>Method:</b> USDT / USDC / BNB (BEP20)\n"
        "• <b>Network:</b> BNB Smart Chain (BEP20)"
        "</blockquote>\n\n"
        f"{check_ic} <b>Pay on the next screen</b> so your transaction hash can be verified automatically.\n\n"
        f"{warn_ic} <b>Wrong network or failed tx = delay.</b>\n"
        "<i>Make sure you send on BNB Smart Chain (BEP20) and paste the valid <code>0x...</code> transaction hash on the next step.</i>"
    )
    keyboard = InlineKeyboardMarkup([
        [
            styled_btn(
                "Okay I understand" if check_id else "✅ Okay I understand",
                callback_data="bep20_confirm_ok",
                style="success",
                icon_emoji_id=check_id,
            )
        ],
        [styled_btn("⬅️ Back", callback_data="menu_deposit", style="danger")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    return ConversationHandler.END


async def bep20_confirm_ok(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    text = (
        "🪙 <b>Deposit via BEP20 (BNB Smart Chain)</b>\n\n"
        "Send <b>USDT / USDC / BNB (BEP20)</b> to:\n"
        f"<code>{BEP20_WALLET}</code>\n\n"
        "⚠️ Use <b>BNB Smart Chain (BEP20)</b> only.\n"
        "Once sent, <b>paste your Transaction Hash (<code>0x...</code>)</b> here to credit your wallet:"
    )
    keyboard = InlineKeyboardMarkup([[styled_btn("❌ Cancel", callback_data="menu_deposit", style="danger")]])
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
            return False, "⏳ Transaction not found yet. Wait a few seconds and send the hash again.", Decimal("0")
        if receipt.get("status") != "0x1":
            return False, "❌ Transaction failed on-chain.", Decimal("0")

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

        return False, "❌ No transfer to our BEP20 wallet found in this transaction.", Decimal("0")


async def receive_deposit_tx(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    tx_hash = update.message.text.strip()
    if not re.fullmatch(r"0x[a-fA-F0-9]{64}", tx_hash):
        await update.message.reply_text(
            "⚠️ Invalid hash format. Send a 66-character <code>0x...</code> transaction hash or /start.",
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
                await update.message.reply_text("🚫 This transaction hash has <b>already been credited</b>.", parse_mode="HTML")
                return ConversationHandler.END

    checking_msg = await update.message.reply_text("🔍 Verifying BEP20 transaction on BNB Smart Chain...")
    ok, label, usd_amount = await inspect_bep20_deposit(normalized_hash)

    if not ok or usd_amount <= 0:
        await checking_msg.edit_text(f"{html.escape(label)}\n\nSend another hash or /start.", parse_mode="HTML")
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

    shop_id = get_emoji_id("emoji_shop")
    await checking_msg.edit_text(
        "✅ <b>Deposit Confirmed!</b>\n\n"
        f"• <b>Received:</b> {html.escape(label)}\n"
        f"• <b>Credited:</b> <code>${usd_amount:.2f} USD</code>\n"
        f"• <b>New Wallet Balance:</b> <code>${new_balance:.2f} USD</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [styled_btn("Go to Shop", callback_data="menu_shop", style="primary", icon_emoji_id=shop_id)]
        ]),
    )
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            "💵 <b>BEP20 Wallet Deposit</b>\n"
            f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
            f"Amount: {html.escape(label)} (<code>${usd_amount:.2f}</code>)\n"
            f"Tx: <code>https://bscscan.com/tx/{normalized_hash}</code>"
        ),
        parse_mode="HTML",
    )
    return ConversationHandler.END


async def buy_netflix_monthly(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    ensure_user(user)
    price = get_account_price_usd()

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
        dep_id = get_emoji_id("emoji_deposit")
        await query.edit_message_text(
            "❌ <b>Insufficient Wallet Balance</b>\n\n"
            f"Price: <b>${price:.2f} USD</b>\n"
            f"Your Balance: <b>${bal:.2f} USD</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("Deposit via BEP20", callback_data="deposit_bep20", style="success", icon_emoji_id=dep_id)],
                [styled_btn("⬅️ Back to Menu", callback_data="back_home")],
            ]),
        )
        return

    status_msg = await query.edit_message_text("🔄 Payment deducted. Checking & validating Netflix accounts...")

    assigned_account = None
    while True:
        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, email, password
                    FROM netflix_accounts
                    WHERE status = 'available'
                    ORDER BY id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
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
                        VALUES (%s, 'Netflix Monthly', 'wallet', %s, %s, 'fulfilled')
                        """,
                        (user.id, price, acc_id),
                    )
                    conn.commit()
                    clean_password = password.split("|", 1)[0].strip()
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
        nf_ic = tg_emoji(get_emoji_id("emoji_netflix"), "🎬")
        await status_msg.edit_text(
            f"{nf_ic} <b>Netflix Monthly Delivered!</b>\n\n"
            f"📧 Email: <code>{html.escape(assigned_account['email'])}</code>\n"
            f"🔑 Password: <code>{html.escape(assigned_account['password'])}</code>\n"
            f"⏳ Mail Access: <b>30 Days</b> (Sign-In, Verification, HH &amp; Reset)\n\n"
            "<i>Tap below or use 'Get Mail Code / HH' on the main menu anytime to fetch codes for this email.</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("🔐 Get Code / HH / Reset", callback_data=f"get_code_{assigned_account['id']}", style="primary")],
                [styled_btn("⬅️ Main Menu", callback_data="back_home", style="success")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                "🎬 <b>Netflix Monthly Sold</b>\n"
                f"User: <code>{user.id}</code> (@{html.escape(user.username or 'N/A')})\n"
                f"Account: <code>{html.escape(assigned_account['email'])}</code>\n"
                f"Paid: <code>${price:.2f} USD</code> (Wallet)\n"
                f"Mail Access: <b>30 days</b>"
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
            f"⚠️ No valid Netflix accounts were in stock. <b>${price:.2f} USD</b> has been automatically refunded to your wallet.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [styled_btn("🛍 Back to Shop", callback_data="menu_shop", style="primary")],
                [styled_btn("🆘 Contact Support", callback_data="menu_support", style="success")],
            ]),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=f"🚨 <b>Netflix Stock Empty</b> — User <code>{user.id}</code> was refunded <code>${price:.2f}</code>.",
            parse_mode="HTML",
        )


# --- ADMIN COMMANDS ---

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
            await update.message.reply_text("⚠️ Days must be a positive number (e.g. 30).")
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
            f"⚠️ Sold account <code>{html.escape(target_email)}</code> not found.",
            parse_mode="HTML",
        )
        return

    acc_email, buyer_id, new_exp = row
    exp_str = new_exp.strftime("%Y-%m-%d")
    await update.message.reply_text(
        f"✅ Renewed mail access for <code>{html.escape(acc_email)}</code> by <b>{days} days</b>.\n"
        f"New expiry: <b>{exp_str}</b> (Buyer ID: <code>{buyer_id}</code>)",
        parse_mode="HTML",
    )
    if buyer_id:
        try:
            await context.bot.send_message(
                chat_id=buyer_id,
                text=(
                    f"✅ <b>Mail Access Renewed!</b>\n\n"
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
        await update.message.reply_text(
            "Send <code>/setemojis</code> along with up to 10 Premium emojis in one message (or reply to a message with them).\n\n"
            "<b>Order:</b>\n"
            "1. Shop\n"
            "2. My Profile\n"
            "3. Deposit\n"
            "4. Support\n"
            "5. Netflix\n"
            "6. Channel\n"
            "7. Hand wave (Hey)\n"
            "8. Wallet\n"
            "9. Check (Okay)\n"
            "10. Warning",
            parse_mode="HTML",
        )
        return

    saved = []
    for key, cid in zip(EMOJI_SETTING_KEYS, ids):
        set_setting(key, cid)
        saved.append(f"• <code>{key}</code> = <code>{cid}</code>")

    await update.message.reply_text(
        "✅ <b>Saved custom emojis!</b> Run /start to see them.\n\n" + "\n".join(saved),
        parse_mode="HTML",
    )


async def cmd_setprice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text(f"Current price: <b>${get_account_price_usd():.2f}</b>", parse_mode="HTML")
        return
    try:
        p = Decimal(context.args[0])
        if p <= 0:
            raise ValueError()
        set_account_price_usd(p.quantize(Decimal("0.01")))
        await update.message.reply_text(f"✅ Netflix Monthly price set to <b>${p:.2f} USD</b>.", parse_mode="HTML")
    except Exception:
        await update.message.reply_text("Usage: <code>/setprice 5.00</code>", parse_mode="HTML")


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
    await update.message.reply_text(f"✅ Channel link updated to: {raw}", disable_web_page_preview=True)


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
            f"✅ Added <code>${amount:.2f}</code> to <code>{target_id}</code>. New balance: <code>${new_bal:.2f}</code>.",
            parse_mode="HTML",
        )
    except Exception as e:
        await update.message.reply_text(f"⚠️ Error: <code>{html.escape(str(e))}</code>", parse_mode="HTML")


async def cmd_addaccount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    raw = " ".join(context.args).strip()
    if ":" not in raw:
        await update.message.reply_text(
            "Usage: <code>/addaccount email@example.com:password|cookie</code>",
            parse_mode="HTML",
        )
        return
    email, password = raw.split(":", 1)
    ok, msg = add_single_account(email, password)
    await update.message.reply_text(f"{'✅' if ok else '⚠️'} {msg}", parse_mode="HTML")


async def cmd_addbulk_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    await update.message.reply_text(
        "📥 Paste <code>email:password|cookie</code> lines (one per line), or /cancel:",
        parse_mode="HTML",
    )
    return WAITING_BULK_ACCOUNTS


async def cmd_addbulk_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    added, skipped = 0, 0
    for ln in update.message.text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        if ":" not in ln:
            skipped += 1
            continue
        email, password = ln.split(":", 1)
        ok, _ = add_single_account(email, password)
        if ok:
            added += 1
        else:
            skipped += 1
    await update.message.reply_text(f"📊 Added <b>{added}</b>, skipped <b>{skipped}</b>.", parse_mode="HTML")
    return ConversationHandler.END


async def cmd_stock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status, COUNT(*) FROM netflix_accounts GROUP BY status")
            counts = dict(cur.fetchall())
    await update.message.reply_text(
        f"📦 <b>Stock</b> (Price: <b>${get_account_price_usd():.2f}</b>)\n"
        f"🟢 Available: <b>{counts.get('available', 0)}</b>\n"
        f"🔄 Checking: <b>{counts.get('checking', 0)}</b>\n"
        f"🔵 Sold: <b>{counts.get('sold', 0)}</b>\n"
        f"🔴 Invalid: <b>{counts.get('invalid', 0)}</b>",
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
    await update.message.reply_text(
        "📊 <b>Bot Statistics</b>\n\n"
        f"• <b>Total Users:</b> {user_count}\n"
        f"• <b>User Wallet Balances:</b> <code>${Decimal(str(total_wallet)):.2f}</code>\n"
        f"• <b>Total Deposits:</b> {dep_count} (<code>${Decimal(str(total_dep)):.2f}</code>)\n"
        f"• <b>Total Orders:</b> {ord_count} (<code>${Decimal(str(total_rev)):.2f}</code>)\n"
        f"• <b>IMAP Configured:</b> {'✅ Yes' if (IMAP_EMAIL and IMAP_APP_PASSWORD) else '❌ No'}",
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
        "👤 <b>User Info</b>\n\n"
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

    status_msg = await update.message.reply_text(f"📢 Broadcasting to {len(user_ids)} users...")
    sent, failed = 0, 0
    for uid in user_ids:
        try:
            await context.bot.send_message(chat_id=uid, text=msg_text, parse_mode="HTML")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await status_msg.edit_text(f"📢 Broadcast complete.\n✅ Sent: <b>{sent}</b>\n❌ Failed: <b>{failed}</b>", parse_mode="HTML")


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
    await update.message.reply_text(f"✅ Reset <b>{count}</b> account(s) back to <code>available</code>.", parse_mode="HTML")


async def cmd_adminhelp(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    await update.message.reply_text(
        "🛠 <b>Admin Commands</b>\n\n"
        "• <code>/renew &lt;email&gt; [days]</code> — Extend buyer's mail access (default 30d)\n"
        "• <code>/setemojis</code> + up to 10 Premium emojis — Save custom icons\n"
        "• <code>/setprice 5.00</code> — Set Netflix Monthly price\n"
        "• <code>/setchannel https://t.me/yourchannel</code> — Set Channel link\n"
        "• <code>/addaccount email:pass|cookie</code> — Add 1 Netflix account\n"
        "• <code>/addbulk</code> — Paste multiple <code>email:pass|cookie</code> lines\n"
        "• <code>/stock</code> — View available/sold/invalid counts\n"
        "• <code>/stats</code> — View users, deposits, orders, &amp; IMAP status\n"
        "• <code>/user &lt;user_id&gt;</code> — Inspect a specific user\n"
        "• <code>/broadcast &lt;text&gt;</code> — Message all users\n"
        "• <code>/errors</code> — View last_error for recent accounts\n"
        "• <code>/resetstock</code> — Reset invalid/checking accounts to available\n"
        "• <code>/addbalance &lt;user_id&gt; &lt;amount&gt;</code> — Credit user wallet",
        parse_mode="HTML",
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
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
            CommandHandler("addbulk", cmd_addbulk_start),
        ],
        states={
            WAITING_DEPOSIT_TX: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_deposit_tx)],
            WAITING_BULK_ACCOUNTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_addbulk_receive)],
            WAITING_MAIL_LOOKUP: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_mail_lookup)],
        },
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("cancel", cmd_cancel),
            CallbackQueryHandler(start, pattern="^back_home$"),
        ],
        allow_reentry=True,
    )

    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("renew", cmd_renew))
    app.add_handler(CommandHandler("setemojis", cmd_setemojis))
    app.add_handler(CommandHandler("setprice", cmd_setprice))
    app.add_handler(CommandHandler("setchannel", cmd_setchannel))
    app.add_handler(CommandHandler("addbalance", cmd_addbalance))
    app.add_handler(CommandHandler("addaccount", cmd_addaccount))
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
    app.add_handler(CallbackQueryHandler(handle_get_code, pattern=r"^get_code_\d+$"))
    app.add_handler(CallbackQueryHandler(menu_deposit, pattern="^menu_deposit$"))
    app.add_handler(CallbackQueryHandler(menu_support, pattern="^menu_support$"))
    app.add_handler(CallbackQueryHandler(deposit_bep20, pattern="^deposit_bep20$"))
    app.add_handler(CallbackQueryHandler(deposit_qris, pattern="^deposit_qris$"))
    app.add_handler(CallbackQueryHandler(qris_deposit_done, pattern="^qris_deposit_done$"))
    app.add_handler(CallbackQueryHandler(buy_netflix_monthly, pattern="^buy_netflix_monthly$"))
    app.add_handler(CallbackQueryHandler(start, pattern="^back_home$"))

    print("Bot is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
