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

PUBLIC_PATHS = frozenset(
    {
        "/fapi/v1/time",
        "/fapi/v1/klines",
        "/fapi/v1/premiumIndex",
        "/fapi/v1/ticker/bookTicker",
        "/fapi/v2/ticker/price",
        "/fapi/v1/depth",
        "/fapi/v1/trades",
    }
)
INTERVAL_MILLISECONDS = {"1m": 60_000, "1h": 3_600_000, "4h": 14_400_000}


class BinancePublicDataError(RuntimeError):
    pass


class BinancePublicClient:
    source_name = "BINANCE_USDM"
    source_label = "Binance U本位永续"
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
        if base_url.rstrip("/") != "https://fapi.binance.com":
            raise ValueError("Only the official Binance USD-M public endpoint is allowed")
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
            transport=transport,
            proxy=proxy,
            trust_env=trust_env,
            headers={"Accept": "application/json", "User-Agent": "sol-paper-trader/0.1"},
        )

    def close(self) -> None:
        self._client.close()

    def fetch_server_time(self) -> datetime:
        payload = self._get_json("/fapi/v1/time")
        if not isinstance(payload, dict):
            raise BinancePublicDataError("Binance server-time response is not an object")
        return _from_milliseconds(_required_int(payload, "serverTime"))

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        if interval not in INTERVAL_MILLISECONDS:
            raise ValueError(f"Unsupported interval: {interval}")
        if not 1 <= limit <= 1500:
            raise ValueError("Kline limit must be between 1 and 1500")

        payload = self._get_json(
            "/fapi/v1/klines",
            params={"symbol": symbol, "interval": interval, "limit": limit},
        )
        if not isinstance(payload, list):
            raise BinancePublicDataError("Binance kline response is not an array")

        server_ms = _to_milliseconds(server_time)
        closed: list[ClosedKline] = []
        for raw in payload:
            if not isinstance(raw, list) or len(raw) < 9:
                raise BinancePublicDataError("Binance returned a malformed kline row")
            close_ms = _coerce_int(raw[6], "kline close time")
            if server_ms < close_ms + 5_001:
                continue
            item = ClosedKline(
                source=self.source_name,
                symbol=symbol,
                interval=interval,
                open_time=_from_milliseconds(_coerce_int(raw[0], "kline open time")),
                close_time=_from_milliseconds(close_ms),
                open=_coerce_decimal(raw[1], "kline open"),
                high=_coerce_decimal(raw[2], "kline high"),
                low=_coerce_decimal(raw[3], "kline low"),
                close=_coerce_decimal(raw[4], "kline close"),
                volume=_coerce_decimal(raw[5], "kline volume"),
                trade_count=_coerce_int(raw[8], "kline trade count"),
            )
            _validate_kline(item)
            closed.append(item)

        closed.sort(key=lambda item: item.open_time)
        _validate_contiguous(closed, INTERVAL_MILLISECONDS[interval])
        return closed

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot:
        ticker = self._expect_object(
            self._get_json("/fapi/v2/ticker/price", params={"symbol": symbol}),
            "price ticker",
        )
        premium = self._expect_object(
            self._get_json("/fapi/v1/premiumIndex", params={"symbol": symbol}),
            "mark price",
        )
        book = self._expect_object(
            self._get_json("/fapi/v1/ticker/bookTicker", params={"symbol": symbol}),
            "book ticker",
        )
        for payload in (ticker, premium, book):
            if payload.get("symbol") != symbol:
                raise BinancePublicDataError("Binance returned data for an unexpected symbol")

        bid = _required_decimal(book, "bidPrice")
        ask = _required_decimal(book, "askPrice")
        if bid <= 0 or ask <= 0 or ask < bid:
            raise BinancePublicDataError("Binance returned an invalid best bid/ask")
        midpoint = (ask + bid) / Decimal("2")
        spread_pct = ((ask - bid) / midpoint) * Decimal("100")
        source_ms = max(
            _optional_int(ticker, "time") or 0,
            _required_int(premium, "time"),
            _required_int(book, "time"),
        )

        return MarketPriceSnapshot(
            source=self.source_name,
            symbol=symbol,
            observed_at=datetime.now(UTC),
            source_time=_from_milliseconds(source_ms),
            last_price=_required_decimal(ticker, "price"),
            mark_price=_required_decimal(premium, "markPrice"),
            index_price=_required_decimal(premium, "indexPrice"),
            funding_rate=_required_decimal(premium, "lastFundingRate"),
            next_funding_at=_from_milliseconds(_required_int(premium, "nextFundingTime")),
            bid_price=bid,
            ask_price=ask,
            spread_pct=spread_pct,
        )

    def fetch_microstructure(
        self, *, symbol: str, depth: int, trades: int
    ) -> MarketMicrostructure:
        if depth not in {5, 10, 20}:
            raise ValueError("Binance depth must be 5, 10, or 20")
        if not 1 <= trades <= 100:
            raise ValueError("Trade limit must be between 1 and 100")
        book = self._expect_object(
            self._get_json("/fapi/v1/depth", params={"symbol": symbol, "limit": depth}),
            "order book",
        )
        raw_trades = self._get_json(
            "/fapi/v1/trades", params={"symbol": symbol, "limit": trades}
        )
        if not isinstance(raw_trades, list):
            raise BinancePublicDataError("Binance recent trades response is not an array")
        bids = _book_levels(book.get("bids"), "bids", depth)
        asks = _book_levels(book.get("asks"), "asks", depth)
        parsed_trades: list[PublicTrade] = []
        for raw in raw_trades:
            if not isinstance(raw, dict):
                raise BinancePublicDataError("Binance returned a malformed recent trade")
            parsed_trades.append(
                PublicTrade(
                    trade_id=str(_required_int(raw, "id")),
                    price=_required_decimal(raw, "price"),
                    quantity=_required_decimal(raw, "qty"),
                    taker_side="SELL" if raw.get("isBuyerMaker") is True else "BUY",
                    traded_at=_from_milliseconds(_required_int(raw, "time")),
                )
            )
        source_ms = max(
            _optional_int(book, "T") or 0,
            _optional_int(book, "E") or 0,
            max((int(item.traded_at.timestamp() * 1000) for item in parsed_trades), default=0),
        )
        return MarketMicrostructure(
            source=self.source_name,
            source_label=self.source_label,
            state=MicrostructureState.READY,
            is_live=True,
            refreshed_at=datetime.now(UTC),
            source_time=_from_milliseconds(source_ms),
            sequence_id=_optional_int(book, "lastUpdateId"),
            quantity_unit="SOL",
            bids=tuple(bids),
            asks=tuple(asks),
            recent_trades=tuple(parsed_trades),
        )

    def _get_json(self, path: str, params: dict[str, object] | None = None) -> Any:
        if path not in PUBLIC_PATHS:
            raise ValueError(f"Endpoint is not in the public market-data allowlist: {path}")
        try:
            response = self._client.get(path, params=params)
            response.raise_for_status()
            return response.json()
        except httpx.TimeoutException as exc:
            raise BinancePublicDataError(
                f"Binance public market request timed out: {path}"
            ) from exc
        except httpx.ConnectError as exc:
            raise BinancePublicDataError(
                f"Binance public market connection failed: {path}"
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise BinancePublicDataError(f"Binance public market request failed: {path}") from exc

    @staticmethod
    def _expect_object(payload: Any, label: str) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise BinancePublicDataError(f"Binance {label} response is not an object")
        return payload


def _validate_kline(item: ClosedKline) -> None:
    if item.high < max(item.open, item.close, item.low):
        raise BinancePublicDataError("Kline high is below another OHLC value")
    if item.low > min(item.open, item.close, item.high):
        raise BinancePublicDataError("Kline low is above another OHLC value")


def _book_levels(payload: Any, label: str, limit: int) -> list[OrderBookLevel]:
    if not isinstance(payload, list) or not payload:
        raise BinancePublicDataError(f"Binance {label} response is not an array")
    result: list[OrderBookLevel] = []
    for raw in payload[:limit]:
        if not isinstance(raw, list) or len(raw) < 2:
            raise BinancePublicDataError(f"Binance returned a malformed {label} level")
        result.append(
            OrderBookLevel(
                price=_coerce_decimal(raw[0], f"{label} price"),
                quantity=_coerce_decimal(raw[1], f"{label} quantity"),
            )
        )
    return result


def _validate_contiguous(klines: list[ClosedKline], interval_ms: int) -> None:
    for previous, current in zip(klines, klines[1:], strict=False):
        difference = _to_milliseconds(current.open_time) - _to_milliseconds(previous.open_time)
        if difference != interval_ms:
            raise BinancePublicDataError(
                f"Closed kline gap detected after {previous.open_time.isoformat()}"
            )


def _required_decimal(payload: dict[str, Any], key: str) -> Decimal:
    if key not in payload:
        raise BinancePublicDataError(f"Binance response is missing {key}")
    return _coerce_decimal(payload[key], key)


def _coerce_decimal(value: Any, label: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise BinancePublicDataError(f"Binance returned an invalid decimal for {label}") from exc
    if not result.is_finite():
        raise BinancePublicDataError(f"Binance returned a non-finite decimal for {label}")
    return result


def _required_int(payload: dict[str, Any], key: str) -> int:
    if key not in payload:
        raise BinancePublicDataError(f"Binance response is missing {key}")
    return _coerce_int(payload[key], key)


def _optional_int(payload: dict[str, Any], key: str) -> int | None:
    return _coerce_int(payload[key], key) if key in payload else None


def _coerce_int(value: Any, label: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise BinancePublicDataError(f"Binance returned an invalid integer for {label}") from exc


def _from_milliseconds(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=UTC)


def _to_milliseconds(value: datetime) -> int:
    return int(value.timestamp() * 1000)
