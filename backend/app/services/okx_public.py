# free signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.domain.models import (
    ClosedKline,
    MarketMicrostructure,
    MarketPriceSnapshot,
    MicrostructureState,
    OrderBookLevel,
    PublicTrade,
)
from app.services.market_provider import MarketProviderError

INTERVALS = {"1m": "1m", "1h": "1H", "4h": "4H"}


class OkxPublicClient:
    source_name = "OKX_SWAP"
    source_label = "OKX USDT永续参考行情"
    evaluation_eligible = True
    feed_kind = "REAL"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 8.0,
        transport: httpx.BaseTransport | None = None,
        proxy: str | None = None,
        trust_env: bool = False,
    ) -> None:
        if base_url.rstrip("/") != "https://www.okx.com":
            raise ValueError("Only the official OKX public endpoint is allowed")
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
            transport=transport,
            proxy=proxy,
            trust_env=trust_env,
            headers={"Accept": "application/json", "User-Agent": "sol-paper-trader/1.0"},
        )

    def close(self) -> None:
        self._client.close()

    def fetch_server_time(self) -> datetime:
        data = self._data("/api/v5/public/time")
        return _time(_integer(data[0], "ts"))

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        if interval not in INTERVALS:
            raise ValueError(f"Unsupported interval: {interval}")
        rows = self._data(
            "/api/v5/market/candles",
            {"instId": _instrument(symbol), "bar": INTERVALS[interval], "limit": min(limit, 300)},
        )
        while len(rows) < limit:
            oldest = min(int(row[0]) for row in rows if isinstance(row, list) and row)
            try:
                older = self._data(
                    "/api/v5/market/history-candles",
                    {
                        "instId": _instrument(symbol),
                        "bar": INTERVALS[interval],
                        "after": oldest,
                        "limit": min(100, limit - len(rows)),
                    },
                )
            except MarketProviderError:
                break
            known = {str(row[0]) for row in rows if isinstance(row, list) and row}
            new_rows = [
                row for row in older if isinstance(row, list) and row and str(row[0]) not in known
            ]
            if not new_rows:
                break
            rows.extend(new_rows)
        result: list[ClosedKline] = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 9 or str(row[8]) != "1":
                continue
            open_ms = int(row[0])
            interval_ms = (
                60_000
                if interval == "1m"
                else 3_600_000
                if interval == "1h"
                else 14_400_000
            )
            close_ms = open_ms + interval_ms - 1
            if server_time.timestamp() * 1000 < close_ms + 5_001:
                continue
            result.append(
                ClosedKline(
                    source=self.source_name,
                    symbol=symbol,
                    interval=interval,
                    open_time=_time(open_ms),
                    close_time=_time(close_ms),
                    open=_decimal(row[1], "open"),
                    high=_decimal(row[2], "high"),
                    low=_decimal(row[3], "low"),
                    close=_decimal(row[4], "close"),
                    volume=_decimal(row[5], "volume", constraint="non_negative"),
                    trade_count=0,
                )
            )
        result.sort(key=lambda item: item.open_time)
        return result

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot:
        inst_id = _instrument(symbol)
        ticker = self._data("/api/v5/market/ticker", {"instId": inst_id})[0]
        mark = self._data("/api/v5/public/mark-price", {"instType": "SWAP", "instId": inst_id})[0]
        funding = self._data("/api/v5/public/funding-rate", {"instId": inst_id})[0]
        bid = _decimal(ticker["bidPx"], "bidPx")
        ask = _decimal(ticker["askPx"], "askPx")
        midpoint = (bid + ask) / Decimal("2")
        mark_price = _decimal(mark["markPx"], "markPx")
        return MarketPriceSnapshot(
            source=self.source_name,
            symbol=symbol,
            observed_at=datetime.now(UTC),
            source_time=_time(_integer(ticker, "ts")),
            last_price=_decimal(ticker["last"], "last"),
            mark_price=mark_price,
            index_price=mark_price,
            funding_rate=_decimal(funding["fundingRate"], "fundingRate", constraint="finite"),
            next_funding_at=_time(_integer(funding, "nextFundingTime")),
            bid_price=bid,
            ask_price=ask,
            spread_pct=((ask - bid) / midpoint) * Decimal("100"),
        )

    def fetch_microstructure(
        self, *, symbol: str, depth: int, trades: int
    ) -> MarketMicrostructure:
        if not 1 <= depth <= 20:
            raise ValueError("Depth must be between 1 and 20")
        if not 1 <= trades <= 100:
            raise ValueError("Trade limit must be between 1 and 100")
        inst_id = _instrument(symbol)
        book = self._data("/api/v5/market/books", {"instId": inst_id, "sz": depth})[0]
        raw_trades = self._data(
            "/api/v5/market/trades", {"instId": inst_id, "limit": trades}
        )
        if not isinstance(book, dict):
            raise MarketProviderError("OKX returned invalid order book")
        bids = _book_levels(book.get("bids"), "bids", depth)
        asks = _book_levels(book.get("asks"), "asks", depth)
        parsed_trades: list[PublicTrade] = []
        for raw in raw_trades:
            if not isinstance(raw, dict):
                raise MarketProviderError("OKX returned invalid recent trade")
            side = str(raw.get("side", "")).upper()
            parsed_trades.append(
                PublicTrade(
                    trade_id=str(raw.get("tradeId", "")),
                    price=_decimal(raw.get("px"), "trade price"),
                    quantity=_decimal(raw.get("sz"), "trade quantity"),
                    taker_side=side,
                    traded_at=_time(_integer(raw, "ts")),
                )
            )
        source_time = _time(_integer(book, "ts"))
        return MarketMicrostructure(
            source=self.source_name,
            source_label=self.source_label,
            state=MicrostructureState.READY,
            is_live=True,
            refreshed_at=datetime.now(UTC),
            source_time=source_time,
            sequence_id=_optional_integer(book, "seqId"),
            quantity_unit="CONTRACTS",
            bids=tuple(bids),
            asks=tuple(asks),
            recent_trades=tuple(parsed_trades),
        )

    def _data(self, path: str, params: dict[str, object] | None = None) -> list[Any]:
        try:
            response = self._client.get(path, params=params)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise MarketProviderError(f"OKX public market request failed: {path}") from exc
        if not isinstance(payload, dict) or payload.get("code") != "0":
            raise MarketProviderError(f"OKX returned an error for {path}")
        data = payload.get("data")
        if not isinstance(data, list) or not data:
            raise MarketProviderError(f"OKX returned no data for {path}")
        return data


def _instrument(symbol: str) -> str:
    if symbol != "SOLUSDT":
        raise ValueError("Only SOLUSDT is supported in v1")
    return "SOL-USDT-SWAP"


def _time(milliseconds: int) -> datetime:
    return datetime.fromtimestamp(milliseconds / 1000, tz=UTC)


def _integer(payload: dict[str, Any], key: str) -> int:
    try:
        return int(payload[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketProviderError(f"OKX returned invalid {key}") from exc


def _optional_integer(payload: dict[str, Any], key: str) -> int | None:
    return _integer(payload, key) if key in payload else None


def _book_levels(payload: Any, label: str, limit: int) -> list[OrderBookLevel]:
    if not isinstance(payload, list) or not payload:
        raise MarketProviderError(f"OKX returned invalid {label}")
    result: list[OrderBookLevel] = []
    for raw in payload[:limit]:
        if not isinstance(raw, list) or len(raw) < 2:
            raise MarketProviderError(f"OKX returned invalid {label} level")
        result.append(
            OrderBookLevel(
                price=_decimal(raw[0], f"{label} price"),
                quantity=_decimal(raw[1], f"{label} quantity", constraint="non_negative"),
                order_count=(int(raw[3]) if len(raw) > 3 and str(raw[3]) else None),
            )
        )
    return result


def _decimal(value: Any, label: str, *, constraint: str = "positive") -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise MarketProviderError(f"OKX returned invalid {label}") from exc
    if not result.is_finite():
        raise MarketProviderError(f"OKX returned invalid {label}")
    if constraint == "positive" and result <= 0:
        raise MarketProviderError(f"OKX returned invalid {label}")
    if constraint == "non_negative" and result < 0:
        raise MarketProviderError(f"OKX returned invalid {label}")
    return result
