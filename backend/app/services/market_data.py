# free signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Event, RLock, Thread
from time import perf_counter
from typing import Protocol

from app.domain.models import (
    KlineReadiness,
    MarketDataState,
    MarketFeedKind,
    MarketMicrostructure,
    MarketOverview,
    MicrostructureState,
)
from app.persistence.database import Database
from app.services.market_provider import (
    FallbackMarketProvider,
    MarketProviderError,
    MarketRefreshPayload,
    PublicMarketProvider,
)

SYMBOL = "SOLUSDT"
KLINE_REQUIREMENTS = {"1m": 500, "1h": 500, "4h": 400}
KLINE_FETCH_LIMIT = 500
MICRO_DEPTH = 10
MICRO_TRADES = 30


class MarketHealthObserver(Protocol):
    def set_market_data_health(self, *, ready: bool, reason: str) -> None: ...


class MarketDataService:
    def __init__(
        self,
        *,
        database: Database,
        client: PublicMarketProvider,
        observer: MarketHealthObserver,
        enabled: bool,
        poll_seconds: int,
    ) -> None:
        self.database = database
        self.client = client
        self.observer = observer
        self.enabled = enabled
        self.poll_seconds = poll_seconds
        self._lock = RLock()
        self._refresh_lock = RLock()
        self._stop_event = Event()
        self._thread: Thread | None = None
        self._refresh_handler: Callable[[MarketOverview], None] | None = None
        self._overview = MarketOverview(
            symbol=SYMBOL,
            state=MarketDataState.SYNCING if enabled else MarketDataState.DISABLED,
            signals_allowed=False,
            quality_issues=("INITIAL_SYNC_PENDING",) if enabled else ("MARKET_DATA_DISABLED",),
        )
        self._microstructure = MarketMicrostructure(
            refreshed_at=datetime.now(UTC),
            state=MicrostructureState.UNAVAILABLE,
            error="等待首次真实微观行情同步",
        )

    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self._thread = Thread(target=self._run, name="public-market-data", daemon=True)
        self._thread.start()

    def set_refresh_handler(self, handler: Callable[[MarketOverview], None]) -> None:
        self._refresh_handler = handler

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        with self._refresh_lock:
            self.client.close()

    def replace_client(self, client: PublicMarketProvider) -> None:
        with self._refresh_lock:
            previous = self.client
            self.client = client
            previous.close()
            self._set_overview(
                MarketOverview(
                    symbol=SYMBOL,
                    state=MarketDataState.SYNCING,
                    signals_allowed=False,
                    quality_issues=("INITIAL_SYNC_PENDING",),
                )
            )
            self._set_microstructure(
                MarketMicrostructure(
                    refreshed_at=datetime.now(UTC),
                    state=MicrostructureState.UNAVAILABLE,
                    error="行情源已切换，等待重新同步",
                )
            )

    def get_overview(self) -> MarketOverview:
        with self._lock:
            return self._overview.model_copy(deep=True)

    def get_microstructure(self) -> MarketMicrostructure:
        with self._lock:
            return self._microstructure.model_copy(deep=True)

    def refresh_once(self) -> MarketOverview:
        with self._refresh_lock:
            return self._refresh_locked()

    def _refresh_locked(self) -> MarketOverview:
        started = perf_counter()
        try:
            payload = self._fetch_complete_market()
            server_time = payload.server_time
            batches = payload.klines
            snapshot = payload.snapshot
            all_klines = [item for batch in batches.values() for item in batch]
            self.database.save_market_batch(klines=all_klines, snapshot=snapshot)

            readiness = self._readiness(snapshot.source)
            issues = self._quality_issues(
                server_time=server_time,
                snapshot_time=snapshot.source_time,
                readiness=readiness,
            )
            evaluation_eligible = bool(getattr(self.client, "evaluation_eligible", True))
            feed_kind = MarketFeedKind(getattr(self.client, "feed_kind", "REAL"))
            if not evaluation_eligible:
                issues.append("SYNTHETIC_DEMO_DATA")
            self._refresh_microstructure(snapshot.source)
            blocking_issues = [issue for issue in issues if issue != "SYNTHETIC_DEMO_DATA"]
            overview = MarketOverview(
                symbol=SYMBOL,
                state=MarketDataState.READY if not blocking_issues else MarketDataState.DEGRADED,
                signals_allowed=not blocking_issues,
                source_label=getattr(self.client, "source_label", snapshot.source),
                data_mode=snapshot.source,
                feed_kind=feed_kind,
                is_live=feed_kind is MarketFeedKind.REAL,
                evaluation_eligible=evaluation_eligible,
                refreshed_at=datetime.now(UTC),
                refresh_duration_ms=round((perf_counter() - started) * 1000),
                provider_failures=tuple(getattr(self.client, "failures", ())),
                quality_issues=tuple(issues),
                price=snapshot,
                klines=readiness,
            )
            self._set_overview(overview)
            self.observer.set_market_data_health(
                ready=overview.is_live and overview.signals_allowed,
                reason=(
                    "PUBLIC_MARKET_DATA_READY"
                    if overview.is_live and overview.signals_allowed
                    else "NON_REAL_MARKET_DATA"
                    if not overview.is_live
                    else issues[0]
                ),
            )
            if self._refresh_handler is not None:
                self._refresh_handler(overview)
            return overview
        except (MarketProviderError, RuntimeError, OSError, ValueError, sqlite3.Error) as exc:
            cached_price = self.database.load_latest_market_snapshot(SYMBOL)
            overview = MarketOverview(
                symbol=SYMBOL,
                state=MarketDataState.DEGRADED,
                signals_allowed=False,
                source_label=getattr(self.client, "source_label", "行情不可用"),
                data_mode=getattr(self.client, "source_name", "UNAVAILABLE"),
                feed_kind=(MarketFeedKind.CACHED if cached_price else MarketFeedKind.UNAVAILABLE),
                is_live=False,
                evaluation_eligible=False,
                refreshed_at=datetime.now(UTC),
                refresh_duration_ms=round((perf_counter() - started) * 1000),
                last_error=str(exc),
                provider_failures=tuple(getattr(self.client, "failures", ())),
                quality_issues=("PUBLIC_MARKET_DATA_UNAVAILABLE",),
                price=cached_price,
                klines=self._readiness(cached_price.source if cached_price else None),
            )
            self._set_overview(overview)
            self._set_microstructure(
                MarketMicrostructure(
                    source=cached_price.source if cached_price else "UNAVAILABLE",
                    source_label=getattr(self.client, "source_label", "微观行情不可用"),
                    state=MicrostructureState.UNAVAILABLE,
                    is_live=False,
                    refreshed_at=datetime.now(UTC),
                    error="主行情不可用，微观行情已停止更新",
                )
            )
            self.observer.set_market_data_health(
                ready=False,
                reason="PUBLIC_MARKET_DATA_UNAVAILABLE",
            )
            return overview

    def _fetch_complete_market(self) -> MarketRefreshPayload:
        if isinstance(self.client, FallbackMarketProvider):
            return self.client.fetch_complete_market(
                symbol=SYMBOL,
                intervals=tuple(KLINE_REQUIREMENTS),
                limit=KLINE_FETCH_LIMIT,
            )
        server_time = self.client.fetch_server_time()
        batches = {
            interval: self.client.fetch_closed_klines(
                symbol=SYMBOL,
                interval=interval,
                limit=KLINE_FETCH_LIMIT,
                server_time=server_time,
            )
            for interval in KLINE_REQUIREMENTS
        }
        snapshot = self.client.fetch_price_snapshot(symbol=SYMBOL)
        return MarketRefreshPayload(
            server_time=server_time,
            klines=batches,
            snapshot=snapshot,
        )

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self.refresh_once()
            self._stop_event.wait(self.poll_seconds)

    def _refresh_microstructure(self, source: str) -> None:
        try:
            microstructure = self.client.fetch_microstructure(
                symbol=SYMBOL,
                depth=MICRO_DEPTH,
                trades=MICRO_TRADES,
            )
            if microstructure.source != source:
                raise MarketProviderError("Microstructure source changed during refresh")
            self._set_microstructure(microstructure)
        except (MarketProviderError, RuntimeError, OSError, ValueError) as exc:
            self._set_microstructure(
                MarketMicrostructure(
                    source=source,
                    source_label=getattr(self.client, "source_label", source),
                    state=MicrostructureState.UNAVAILABLE,
                    is_live=False,
                    refreshed_at=datetime.now(UTC),
                    error=str(exc),
                )
            )

    def _readiness(self, source: str | None = None) -> tuple[KlineReadiness, ...]:
        return tuple(
            self.database.get_kline_readiness(
                symbol=SYMBOL,
                interval=interval,
                required_count=required,
                source=source,
            )
            for interval, required in KLINE_REQUIREMENTS.items()
        )

    @staticmethod
    def _quality_issues(
        *,
        server_time: datetime,
        snapshot_time: datetime,
        readiness: tuple[KlineReadiness, ...],
    ) -> list[str]:
        issues: list[str] = []
        if abs(server_time - snapshot_time) > timedelta(seconds=30):
            issues.append("MARKET_SNAPSHOT_STALE")
        for item in readiness:
            if not item.warmed_up:
                issues.append(f"{item.interval.upper()}_WARMUP_INCOMPLETE")
                continue
            if item.latest_close_time is None:
                issues.append(f"{item.interval.upper()}_KLINE_MISSING")
                continue
            expected_interval = (
                timedelta(minutes=1)
                if item.interval == "1m"
                else timedelta(hours=1 if item.interval == "1h" else 4)
            )
            if server_time - item.latest_close_time > expected_interval + timedelta(seconds=90):
                issues.append(f"{item.interval.upper()}_KLINE_STALE")
        return issues

    def _set_overview(self, overview: MarketOverview) -> None:
        with self._lock:
            self._overview = overview

    def _set_microstructure(self, microstructure: MarketMicrostructure) -> None:
        with self._lock:
            self._microstructure = microstructure
