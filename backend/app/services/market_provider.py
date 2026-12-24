# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.domain.models import ClosedKline, MarketMicrostructure, MarketPriceSnapshot


class PublicMarketProvider(Protocol):
    source_name: str
    source_label: str
    evaluation_eligible: bool
    feed_kind: str

    def fetch_server_time(self) -> datetime: ...

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]: ...

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot: ...

    def fetch_microstructure(
        self, *, symbol: str, depth: int, trades: int
    ) -> MarketMicrostructure: ...

    def close(self) -> None: ...


class MarketProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class MarketRefreshPayload:
    server_time: datetime
    klines: dict[str, list[ClosedKline]]
    snapshot: MarketPriceSnapshot


class FallbackMarketProvider:
    """Select one provider for a complete refresh; never mixes a signal snapshot."""

    def __init__(self, providers: list[PublicMarketProvider]) -> None:
        if not providers:
            raise ValueError("At least one market provider is required")
        self._providers = providers
        self._selected: PublicMarketProvider | None = None
        self._failures: list[str] = []

    @property
    def source_name(self) -> str:
        return self._selected.source_name if self._selected else "UNAVAILABLE"

    @property
    def source_label(self) -> str:
        return self._selected.source_label if self._selected else "行情不可用"

    @property
    def evaluation_eligible(self) -> bool:
        return bool(self._selected and self._selected.evaluation_eligible)

    @property
    def feed_kind(self) -> str:
        return self._selected.feed_kind if self._selected else "UNAVAILABLE"

    @property
    def failures(self) -> tuple[str, ...]:
        return tuple(self._failures)

    def fetch_server_time(self) -> datetime:
        self._selected = None
        self._failures = []
        for provider in self._providers:
            try:
                server_time = provider.fetch_server_time()
            except (OSError, RuntimeError, ValueError) as exc:
                self._failures.append(f"{provider.source_name}: {exc}")
                continue
            self._selected = provider
            return server_time
        raise MarketProviderError("All configured public market providers failed")

    def fetch_complete_market(
        self,
        *,
        symbol: str,
        intervals: tuple[str, ...],
        limit: int,
    ) -> MarketRefreshPayload:
        """Fail over only after a complete single-source refresh succeeds."""
        self._selected = None
        self._failures = []
        for provider in self._providers:
            try:
                server_time = provider.fetch_server_time()
                batches = {
                    interval: provider.fetch_closed_klines(
                        symbol=symbol,
                        interval=interval,
                        limit=limit,
                        server_time=server_time,
                    )
                    for interval in intervals
                }
                snapshot = provider.fetch_price_snapshot(symbol=symbol)
            except (OSError, RuntimeError, ValueError) as exc:
                self._failures.append(f"{provider.source_name}: {exc}")
                continue
            self._selected = provider
            return MarketRefreshPayload(
                server_time=server_time,
                klines=batches,
                snapshot=snapshot,
            )
        raise MarketProviderError("All configured public market providers failed")

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        if self._selected is None:
            raise MarketProviderError("No provider is locked for this refresh")
        return self._selected.fetch_closed_klines(
            symbol=symbol,
            interval=interval,
            limit=limit,
            server_time=server_time,
        )

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot:
        if self._selected is None:
            raise MarketProviderError("No provider is locked for this refresh")
        return self._selected.fetch_price_snapshot(symbol=symbol)

    def fetch_microstructure(
        self, *, symbol: str, depth: int, trades: int
    ) -> MarketMicrostructure:
        if self._selected is None:
            raise MarketProviderError("No provider is locked for this refresh")
        return self._selected.fetch_microstructure(symbol=symbol, depth=depth, trades=trades)

    def close(self) -> None:
        for provider in self._providers:
            provider.close()
