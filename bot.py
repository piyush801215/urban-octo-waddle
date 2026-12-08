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

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
KNOWN_TOKENS = {
    "0x55d398326f99059ff775485246999027b3197955": ("USDT", 18, True),
    "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d": ("USDC", 18, True),
}

WAITING_DEPOSIT_TX, WAITING_BULK_ACCOUNTS = 1, 2


def init_db() -> None:
    with open("schema.sql", "r", encoding="utf-8") as f:
        sql = f.read()
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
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
        return False, f"Invalid format: `{email}:{password}`"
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
            return False, f"Already in DB: `{email}`"
        return True, f"Added `{email}`"
    except Exception as e:
        return False, f"DB error for `{email}`: {e}"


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
        [InlineKeyboardButton("🛍 Shop", callback_data="menu_shop")],
        [
            InlineKeyboardButton("👤 My Profile", callback_data="menu_profile"),
            InlineKeyboardButton("💰 Deposit", callback_data="menu_deposit"),
        ],
        [InlineKeyboardButton("🆘 Support", callback_data="menu_support")],
    ])


def back_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Menu", callback_data="back_home")]])


def build_home_text(user, balance: Decimal) -> str:
    name = user.first_name or "there"
    channel_url = get_channel_url()
    return (
        "🏪 *Welcome to the Account Shop*\n\n"
        f"👋 *Hey {name}*\n"
        "_Premium products. Fast delivery. Best prices._\n\n"
        "• 🛍 *Shop:* browse and buy\n"
        "• 💰 *Deposit:* add funds\n"
        "• 👤 *My Profile:* balance and orders\n\n"
        f"📣 *Channel:* [Join Channel]({channel_url})\n\n"
        f"Terms of Service: [Read here]({TOS_URL})\n\n"
        "🎬 *Made By:* @mizu221\n"
        f"💳 *Wallet Balance:* `${balance:.2f} USD`\n\n"
        "_Choose an option below to continue._"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    balance = ensure_user(user)
    text = build_home_text(user, balance)

    if update.message:
        await update.message.reply_text(
            text, parse_mode="Markdown", disable_web_page_preview=True, reply_markup=home_keyboard()
        )
    elif update.callback_query:
        await update.callback_query.answer()
        try:
            await update.callback_query.edit_message_text(
                text, parse_mode="Markdown", disable_web_page_preview=True, reply_markup=home_keyboard()
            )
        except Exception:
            await update.callback_query.message.reply_text(
                text, parse_mode="Markdown", disable_web_page_preview=True, reply_markup=home_keyboard()
            )
    return ConversationHandler.END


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
        "👤 *My Profile*\n\n"
        f"• *Name:* {user.full_name}\n"
        f"• *Telegram ID:* `{user.id}`\n"
        f"• *Wallet Balance:* `${balance:.2f} USD`\n"
        f"• *Total Orders:* *{order_count}*"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💰 Deposit Funds", callback_data="menu_deposit")],
        [InlineKeyboardButton("⬅️ Back to Menu", callback_data="back_home")],
    ])
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)


async def menu_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    text = (
        "🆘 *Customer Support*\n\n"
        "Need help with a deposit, order, or account issue?\n"
        f"Contact our admin directly: *@{ADMIN_USERNAME}*"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"💬 Contact @{ADMIN_USERNAME}", url=f"https://t.me/{ADMIN_USERNAME}")],
        [InlineKeyboardButton("⬅️ Back to Menu", callback_data="back_home")],
    ])
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)


async def menu_shop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    price = get_account_price_usd()
    balance = get_balance(query.from_user.id)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM netflix_accounts WHERE status = 'available'")
            avail = cur.fetchone()[0]

    text = (
        "🛍 *Shop — Available Products*\n\n"
        "🎬 *Netflix Monthly*\n"
        f"• *Price:* `${price:.2f} USD`\n"
        f"• *In Stock:* `{avail}`\n"
        f"• *Your Wallet:* `${balance:.2f} USD`\n\n"
        "Tap below to buy using your wallet balance:"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🎬 Buy Netflix Monthly (${price:.2f})", callback_data="buy_netflix_monthly")],
        [InlineKeyboardButton("💰 Deposit via BEP20", callback_data="deposit_bep20")],
        [InlineKeyboardButton("⬅️ Back to Menu", callback_data="back_home")],
    ])
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)


async def menu_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    balance = get_balance(query.from_user.id)

    text = (
        "💰 *Deposit to Wallet*\n\n"
        f"Current Balance: *${balance:.2f} USD*\n\n"
        "Choose a deposit method:"
    )
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🪙 BEP20 (Auto Tx Check)", callback_data="deposit_bep20"),
            InlineKeyboardButton("🇮🇩 QRIS", callback_data="deposit_qris"),
        ],
        [InlineKeyboardButton("⬅️ Back to Menu", callback_data="back_home")],
    ])
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)
    return ConversationHandler.END


async def deposit_qris(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    caption = (
        "🇮🇩 *QRIS Deposit*\n\n"
        "1. Scan the QRIS code and pay your desired amount.\n"
        "2. Tap below to notify admin so your wallet balance can be credited."
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ I Sent QRIS Payment", callback_data="qris_deposit_done")],
        [InlineKeyboardButton("⬅️ Back", callback_data="menu_deposit")],
    ])
    if QRIS_IMAGE_URL:
        await query.message.reply_photo(photo=QRIS_IMAGE_URL, caption=caption, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await query.edit_message_text(caption, parse_mode="Markdown", reply_markup=keyboard)
    return ConversationHandler.END


async def qris_deposit_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("Notified admin!")
    user = query.from_user
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            "🔔 *QRIS Deposit Claim*\n"
            f"User: {user.full_name} (@{user.username or 'N/A'}, ID: `{user.id}`)\n"
            f"Credit wallet with command: `/addbalance {user.id} 5.00`"
        ),
        parse_mode="Markdown",
    )
    await query.message.reply_text("✅ Admin notified! Your wallet balance will be updated shortly.")


async def deposit_bep20(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    text = (
        "🪙 *Deposit via BEP20 (BNB Smart Chain)*\n\n"
        "Send **USDT / USDC / BNB (BEP20)** to:\n"
        f"`{BEP20_WALLET}`\n\n"
        "⚠️ Use **BNB Smart Chain (BEP20)** only.\n"
        "Once sent, **paste your Transaction Hash (`0x...`)** here to credit your wallet:"
    )
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data="menu_deposit")]])
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=keyboard)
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
            "⚠️ Invalid hash format. Send a 66-character `0x...` transaction hash or /start.",
            parse_mode="Markdown",
        )
        return WAITING_DEPOSIT_TX

    normalized_hash = tx_hash.lower()
    user = update.effective_user
    ensure_user(user)

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM deposits WHERE tx_ref = %s", (normalized_hash,))
            if cur.fetchone():
                await update.message.reply_text("🚫 This transaction hash has *already been credited*.", parse_mode="Markdown")
                return ConversationHandler.END

    checking_msg = await update.message.reply_text("🔍 Verifying BEP20 transaction on BNB Smart Chain...")
    ok, label, usd_amount = await inspect_bep20_deposit(normalized_hash)

    if not ok or usd_amount <= 0:
        await checking_msg.edit_text(f"{label}\n\nSend another hash or /start.", parse_mode="Markdown")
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
        f"✅ *Deposit Confirmed!*\n\n"
        f"• *Received:* {label}\n"
        f"• *Credited:* `${usd_amount:.2f} USD`\n"
        f"• *New Wallet Balance:* `${new_balance:.2f} USD`",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🛍 Go to Shop", callback_data="menu_shop")]]),
    )
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            f"💵 *BEP20 Wallet Deposit*\n"
            f"User: `{user.id}` (@{user.username or 'N/A'})\n"
            f"Amount: {label} (`${usd_amount:.2f}`)\n"
            f"Tx: `https://bscscan.com/tx/{normalized_hash}`"
        ),
        parse_mode="Markdown",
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
        await query.edit_message_text(
            f"❌ *Insufficient Wallet Balance*\n\n"
            f"Price: *${price:.2f} USD*\n"
            f"Your Balance: *${bal:.2f} USD*",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("💰 Deposit via BEP20", callback_data="deposit_bep20")],
                [InlineKeyboardButton("⬅️ Back to Menu", callback_data="back_home")],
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

        is_ok, reason = await check_netflix_credentials(email, password)

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                if is_ok:
                    cur.execute(
                        """
                        UPDATE netflix_accounts
                        SET status = 'sold', sold_to_telegram_id = %s, sold_at = NOW(), last_checked_at = NOW(), last_error = NULL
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
                    assigned_account = {"email": email, "password": password}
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
        await status_msg.edit_text(
            "🎉 *Netflix Monthly Delivered!*\n\n"
            f"📧 Email: `{assigned_account['email']}`\n"
            f"🔑 Password: `{assigned_account['password']}`",
            parse_mode="Markdown",
            reply_markup=back_home_keyboard(),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"🎬 *Netflix Monthly Sold*\n"
                f"User: `{user.id}` (@{user.username or 'N/A'})\n"
                f"Account: `{assigned_account['email']}`\n"
                f"Paid: `${price:.2f} USD` (Wallet)"
            ),
            parse_mode="Markdown",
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
            f"⚠️ No valid Netflix accounts were in stock. *${price:.2f} USD* has been refunded to your wallet.",
            parse_mode="Markdown",
            reply_markup=back_home_keyboard(),
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=f"🚨 *Netflix Stock Empty* — User `{user.id}` was refunded `${price:.2f}`.",
            parse_mode="Markdown",
        )


# --- ADMIN COMMANDS ---

async def cmd_setprice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text(f"Current price: *${get_account_price_usd():.2f}*", parse_mode="Markdown")
        return
    try:
        p = Decimal(context.args[0])
        if p <= 0:
            raise ValueError()
        set_account_price_usd(p.quantize(Decimal("0.01")))
        await update.message.reply_text(f"✅ Netflix Monthly price set to *${p:.2f} USD*.", parse_mode="Markdown")
    except Exception:
        await update.message.reply_text("Usage: `/setprice 5.00`", parse_mode="Markdown")


async def cmd_setchannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    if not context.args:
        await update.message.reply_text(
            f"Current channel: {get_channel_url()}\nUsage: `/setchannel https://t.me/yourchannel`",
            parse_mode="Markdown",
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
        await update.message.reply_text("Usage: `/addbalance <telegram_id> <amount>`", parse_mode="Markdown")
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
            f"✅ Added `${amount:.2f}` to `{target_id}`. New balance: `${new_bal:.2f}`.",
            parse_mode="Markdown",
        )
    except Exception as e:
        await update.message.reply_text(f"⚠️ Error: `{e}`", parse_mode="Markdown")


async def cmd_addaccount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    raw = " ".join(context.args).strip()
    if ":" not in raw:
        await update.message.reply_text("Usage: `/addaccount email@example.com:password123`", parse_mode="Markdown")
        return
    email, password = raw.split(":", 1)
    ok, msg = add_single_account(email, password)
    await update.message.reply_text(f"{'✅' if ok else '⚠️'} {msg}", parse_mode="Markdown")


async def cmd_addbulk_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not is_admin(update):
        return ConversationHandler.END
    await update.message.reply_text("📥 Paste `email:password` lines (one per line), or /cancel:")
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
    await update.message.reply_text(f"📊 Added *{added}*, skipped *{skipped}*.", parse_mode="Markdown")
    return ConversationHandler.END


async def cmd_stock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status, COUNT(*) FROM netflix_accounts GROUP BY status")
            counts = dict(cur.fetchall())
    await update.message.reply_text(
        f"📦 *Stock* (Price: *${get_account_price_usd():.2f}*)\n"
        f"🟢 Available: *{counts.get('available', 0)}*\n"
        f"🔄 Checking: *{counts.get('checking', 0)}*\n"
        f"🔵 Sold: *{counts.get('sold', 0)}*\n"
        f"🔴 Invalid: *{counts.get('invalid', 0)}*",
        parse_mode="Markdown",
    )


async def cmd_adminhelp(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    await update.message.reply_text(
        "🛠 *Admin Commands*\n\n"
        "• `/setprice 5.00` — Set Netflix Monthly price\n"
        "• `/setchannel https://t.me/yourchannel` — Set Channel link\n"
        "• `/addaccount email:pass` — Add 1 Netflix account\n"
        "• `/addbulk` — Paste multiple `email:pass` lines\n"
        "• `/stock` — View available/sold/invalid counts\n"
        "• `/addbalance <user_id> <amount>` — Credit user wallet (e.g., for QRIS)",
        parse_mode="Markdown",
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
            CallbackQueryHandler(deposit_bep20, pattern="^deposit_bep20$"),
            CommandHandler("addbulk", cmd_addbulk_start),
        ],
        states={
            WAITING_DEPOSIT_TX: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_deposit_tx)],
            WAITING_BULK_ACCOUNTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_addbulk_receive)],
        },
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("cancel", cmd_cancel),
            CallbackQueryHandler(start, pattern="^back_home$"),
        ],
        allow_reentry=True,
    )

    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("setprice", cmd_setprice))
    app.add_handler(CommandHandler("setchannel", cmd_setchannel))
    app.add_handler(CommandHandler("addbalance", cmd_addbalance))
    app.add_handler(CommandHandler("addaccount", cmd_addaccount))
    app.add_handler(CommandHandler("stock", cmd_stock))
    app.add_handler(CommandHandler("admin", cmd_adminhelp))

    app.add_handler(CallbackQueryHandler(menu_shop, pattern="^menu_shop$"))
    app.add_handler(CallbackQueryHandler(menu_profile, pattern="^menu_profile$"))
    app.add_handler(CallbackQueryHandler(menu_deposit, pattern="^menu_deposit$"))
    app.add_handler(CallbackQueryHandler(menu_support, pattern="^menu_support$"))
    app.add_handler(CallbackQueryHandler(deposit_qris, pattern="^deposit_qris$"))
    app.add_handler(CallbackQueryHandler(qris_deposit_done, pattern="^qris_deposit_done$"))
    app.add_handler(CallbackQueryHandler(buy_netflix_monthly, pattern="^buy_netflix_monthly$"))
    app.add_handler(CallbackQueryHandler(start, pattern="^back_home$"))

    print("Bot is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
