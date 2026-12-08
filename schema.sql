CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

INSERT INTO bot_settings (key, value)
VALUES ('account_price_usd', '5.00')
ON CONFLICT (key) DO NOTHING;

INSERT INTO bot_settings (key, value)
VALUES ('channel_url', 'https://t.me/your_channel')
ON CONFLICT (key) DO NOTHING;

CREATE TABLE IF NOT EXISTS users (
    telegram_id BIGINT PRIMARY KEY,
    username TEXT,
    full_name TEXT,
    balance_usd NUMERIC(20, 4) NOT NULL DEFAULT 0.0000,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS netflix_accounts (
    id SERIAL PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'available',
    last_error TEXT,
    last_checked_at TIMESTAMPTZ,
    sold_to_telegram_id BIGINT,
    sold_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS orders (
    id SERIAL PRIMARY KEY,
    telegram_id BIGINT NOT NULL REFERENCES users(telegram_id),
    product_name TEXT NOT NULL DEFAULT 'Netflix Monthly',
    payment_method TEXT NOT NULL,
    tx_ref TEXT,
    amount_usd NUMERIC(20, 4) NOT NULL,
    account_id INT REFERENCES netflix_accounts(id),
    status TEXT NOT NULL DEFAULT 'fulfilled',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS deposits (
    id SERIAL PRIMARY KEY,
    telegram_id BIGINT NOT NULL REFERENCES users(telegram_id),
    method TEXT NOT NULL,
    tx_ref TEXT UNIQUE,
    amount_usd NUMERIC(20, 4) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
