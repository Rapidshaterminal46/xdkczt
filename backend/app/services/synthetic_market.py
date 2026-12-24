# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.domain.models import (
    ClosedKline,
    MarketMicrostructure,
    MarketPriceSnapshot,
    MicrostructureState,
)


class SyntheticMarketClient:
    """Deterministic practice feed. Never eligible for research or performance claims."""

    source_name = "SYNTHETIC_DEMO"
    source_label = "合成练习行情（非真实市场）"
    evaluation_eligible = False
    feed_kind = "SYNTHETIC"

    def close(self) -> None:
        return None

    def fetch_server_time(self) -> datetime:
        return datetime.now(UTC)

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        minutes = 1 if interval == "1m" else 60 if interval == "1h" else 240
        hours = Decimal(minutes) / Decimal("60")
        count = min(limit, 500)
        boundary = server_time.replace(second=0, microsecond=0)
        if interval != "1m":
            boundary = boundary.replace(minute=0)
        if interval == "4h":
            boundary = boundary.replace(hour=(boundary.hour // 4) * 4)
        first = boundary - timedelta(minutes=minutes * count)
        rows: list[ClosedKline] = []
        previous = Decimal("128")
        for index in range(count):
            close = _base_close(index, hours)
            open_price = previous
            high = max(open_price, close) + Decimal("0.65")
            low = min(open_price, close) - Decimal("0.65")
            volume = Decimal("50000") + Decimal(str(abs(math.sin(index / 5)) * 18000))
            if interval == "1h" and (index == count - 1 or index % 72 == 0) and len(rows) >= 20:
                close = max(close, max(item.high for item in rows[-20:]) + Decimal("0.10"))
                high = close + Decimal("0.35")
                volume *= Decimal("1.45")
            open_time = first + timedelta(minutes=minutes * index)
            rows.append(
                ClosedKline(
                    source=self.source_name,
                    symbol=symbol,
                    interval=interval,
                    open_time=open_time,
                    close_time=open_time + timedelta(minutes=minutes) - timedelta(milliseconds=1),
                    open=open_price,
                    high=high,
                    low=low,
                    close=close,
                    volume=volume,
                    trade_count=1000 + index,
                )
            )
            previous = close
        return rows

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot:
        now = datetime.now(UTC)
        hour_phase = now.minute / 60 + now.second / 3600
        previous_rows = self.fetch_closed_klines(
            symbol=symbol,
            interval="1h",
            limit=500,
            server_time=now,
        )
        last_close = previous_rows[-1].close
        last = last_close + Decimal(str(math.sin(hour_phase * math.tau) * 0.04))
        bid = last - Decimal("0.01")
        ask = last + Decimal("0.01")
        midpoint = (bid + ask) / Decimal("2")
        next_funding_hour = ((now.hour // 8) + 1) * 8
        if next_funding_hour >= 24:
            next_funding = (now + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
        else:
            next_funding = now.replace(hour=next_funding_hour, minute=0, second=0, microsecond=0)
        return MarketPriceSnapshot(
            source=self.source_name,
            symbol=symbol,
            observed_at=now,
            source_time=now,
            last_price=last,
            mark_price=last - Decimal("0.005"),
            index_price=last - Decimal("0.01"),
            funding_rate=Decimal("0.0001"),
            next_funding_at=next_funding,
            bid_price=bid,
            ask_price=ask,
            spread_pct=((ask - bid) / midpoint) * Decimal("100"),
        )

    def fetch_microstructure(
        self, *, symbol: str, depth: int, trades: int
    ) -> MarketMicrostructure:
        del depth, trades
        return MarketMicrostructure(
            symbol=symbol,
            source=self.source_name,
            source_label=self.source_label,
            state=MicrostructureState.UNSUPPORTED,
            is_live=False,
            refreshed_at=datetime.now(UTC),
            error="合成练习行情不生成虚假盘口或逐笔成交",
        )


def _base_close(index: int, hours: Decimal) -> Decimal:
    wave = Decimal(str(math.sin(index / 8) * 1.7 + math.sin(index / 29) * 3.2))
    drift = Decimal(index) * Decimal("0.045") * hours.sqrt()
    return Decimal("105") + drift + wave
