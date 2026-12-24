ALTER TABLE closed_klines RENAME TO closed_klines_v1;

CREATE TABLE closed_klines (
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL CHECK (interval IN ('1m', '1h', '4h')),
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

INSERT INTO closed_klines(
    source, symbol, interval, open_time, close_time,
    open_price, high_price, low_price, close_price,
    volume, trade_count, stored_at
)
SELECT
    source, symbol, interval, open_time, close_time,
    open_price, high_price, low_price, close_price,
    volume, trade_count, stored_at
FROM closed_klines_v1;

DROP TABLE closed_klines_v1;

CREATE INDEX closed_klines_lookup
ON closed_klines(symbol, interval, open_time DESC);
