ALTER TABLE paper_accounts RENAME TO paper_accounts_v1;

CREATE TABLE paper_accounts (
    account_id TEXT PRIMARY KEY CHECK (
        account_id IN ('SYSTEM_SHADOW', 'USER_PAPER', 'MANUAL_PAPER')
    ),
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

INSERT INTO paper_accounts(account_id, payload_json, updated_at)
SELECT account_id, payload_json, updated_at FROM paper_accounts_v1;

DROP TABLE paper_accounts_v1;

CREATE TABLE IF NOT EXISTS manual_paper_orders (
    order_id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (
        status IN ('OPEN', 'FILLED', 'CANCELLED', 'REJECTED')
    ),
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS manual_paper_orders_status_created
ON manual_paper_orders(status, created_at DESC);

CREATE TABLE IF NOT EXISTS manual_paper_positions (
    position_id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('OPEN', 'CLOSED')),
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS one_open_manual_position
ON manual_paper_positions(symbol)
WHERE status = 'OPEN';
