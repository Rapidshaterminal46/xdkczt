CREATE TABLE IF NOT EXISTS closed_klines (
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL CHECK (interval IN ('1h', '4h')),
    open_time TEXT NOT NULL,
    close_time TEXT NOT NULL,
    open_price TEXT NOT NULL,
    high_price TEXT NOT NULL,
    low_price TEXT NOT NULL,
    close_price TEXT NOT NULL,
    volume TEXT NOT NULL,
    trade_count INTEGER NOT NULL CHECK (trade_count >= 0),
    stored_at TEXT NOT NULL,
    PRIMARY KEY (source, symbol, interval, open_time)
);

CREATE INDEX IF NOT EXISTS closed_klines_lookup
ON closed_klines(symbol, interval, open_time DESC);

CREATE TABLE IF NOT EXISTS market_price_snapshots (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source_time TEXT NOT NULL,
    last_price TEXT NOT NULL,
    mark_price TEXT NOT NULL,
    index_price TEXT NOT NULL,
    funding_rate TEXT NOT NULL,
    next_funding_at TEXT NOT NULL,
    bid_price TEXT NOT NULL,
    ask_price TEXT NOT NULL,
    spread_pct TEXT NOT NULL,
    UNIQUE(source, symbol, source_time)
);

CREATE INDEX IF NOT EXISTS market_price_snapshots_latest
ON market_price_snapshots(symbol, sequence DESC);
