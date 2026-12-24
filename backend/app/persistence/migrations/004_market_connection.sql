CREATE TABLE IF NOT EXISTS market_connection_settings (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    mode TEXT NOT NULL CHECK (
        mode IN ('DIRECT', 'SYSTEM_PROXY', 'CUSTOM_PROXY', 'REMOTE_GATEWAY')
    ),
    custom_proxy_url TEXT,
    gateway_url TEXT,
    synthetic_fallback_enabled INTEGER NOT NULL CHECK (
        synthetic_fallback_enabled IN (0, 1)
    ),
    updated_at TEXT NOT NULL
);
