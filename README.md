# Netflix Account Shop Telegram Bot (Railway Ready)

## Features
- **Welcome Screen (`/start`)**: Displays Shop, My Profile, Deposit, Support, Join Channel link, Terms of Service, and `Made By: @mizu221`.
- **BEP20 Wallet Deposit**: Users deposit USDT/USDC/BNB to your BEP20 wallet and paste their `0x...` transaction hash; the bot verifies it on BNB Smart Chain and credits their wallet automatically.
- **QRIS Deposit**: Users notify admin after paying QRIS; admin credits balance with `/addbalance <user_id> <amount>`.
- **Automated Netflix Validation**: When a buyer purchases **Netflix Monthly** from their wallet, the bot checks available accounts on `netflix.com` via Playwright (with optional residential proxy), skips invalid accounts, and delivers the first working account.
- **Admin Commands**:
  - `/admin` — List all admin commands
  - `/setprice 5.00` — Set Netflix Monthly price in USD
  - `/setchannel https://t.me/yourchannel` — Set the Channel link shown on `/start`
  - `/addaccount email:password` — Add a single Netflix account
  - `/addbulk` — Bulk-import `email:password` lines
  - `/stock` — View available, checking, sold, and invalid account counts
  - `/addbalance <telegram_id> <amount>` — Manually credit a user's wallet

## Railway Environment Variables
Set these in your Railway service **Variables** tab (plus attach a Railway **PostgreSQL** database so `DATABASE_URL` is injected):
- `BOT_TOKEN` — Telegram Bot Token from `@BotFather`
- `ADMIN_CHAT_ID` — Your numeric Telegram user ID
- `ADMIN_USERNAME` — Your Telegram username for the Support button (without `@`)
- `BEP20_WALLET` — Your `0x...` BSC wallet address
- `CHANNEL_URL` — Default channel URL (can also be changed live via `/setchannel`)
- `TOS_URL` — Terms of Service link
- `QRIS_IMAGE_URL` — *(Optional)* Direct image URL for QRIS QR code
- `PROXY_SERVER` — *(Optional)* Residential proxy URL (e.g. `http://host:port`)
- `PROXY_USERNAME` — *(Optional)* Residential proxy username
- `PROXY_PASSWORD` — *(Optional)* Residential proxy password
