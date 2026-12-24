# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.domain.models import (
    ClosedKline,
    MarketMicrostructure,
    MarketPriceSnapshot,
    MicrostructureState,
)
from app.persistence.database import Database
from app.services.binance_public import BinancePublicDataError
from app.services.market_data import KLINE_REQUIREMENTS, MarketDataService
from app.services.market_provider import FallbackMarketProvider
from app.services.synthetic_market import SyntheticMarketClient


class Observer:
    def __init__(self) -> None:
        self.ready = False
        self.reason = ""

    def set_market_data_health(self, *, ready: bool, reason: str) -> None:
        self.ready = ready
        self.reason = reason


class FakeClient:
    source_name = "BINANCE_USDM"
    source_label = "Binance U本位永续"
    evaluation_eligible = True
    feed_kind = "REAL"

    def __init__(self, server_time: datetime) -> None:
        self.server_time = server_time

    def fetch_server_time(self) -> datetime:
        return self.server_time

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        assert symbol == "SOLUSDT"
        assert limit == 500
        count = KLINE_REQUIREMENTS[interval]
        minutes = 1 if interval == "1m" else 60 if interval == "1h" else 240
        latest_open = self.server_time.replace(second=0, microsecond=0) - timedelta(
            minutes=minutes
        )
        if interval != "1m":
            latest_open = latest_open.replace(minute=0)
        if interval == "4h":
            latest_open = latest_open.replace(hour=(latest_open.hour // 4) * 4)
        first_open = latest_open - timedelta(minutes=minutes * (count - 1))
        return [
            ClosedKline(
                symbol=symbol,
                interval=interval,
                open_time=first_open + timedelta(minutes=minutes * index),
                close_time=first_open
                + timedelta(minutes=minutes * (index + 1))
                - timedelta(milliseconds=1),
                open=Decimal("100"),
                high=Decimal("102"),
                low=Decimal("99"),
                close=Decimal("101"),
                volume=Decimal("1000"),
                trade_count=100,
            )
            for index in range(count)
        ]

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot:
        return MarketPriceSnapshot(
            symbol=symbol,
            observed_at=self.server_time,
            source_time=self.server_time - timedelta(seconds=1),
            last_price=Decimal("101.1"),
            mark_price=Decimal("101.05"),
            index_price=Decimal("101.0"),
            funding_rate=Decimal("0.0001"),
            next_funding_at=self.server_time + timedelta(hours=8),
            bid_price=Decimal("101.0"),
            ask_price=Decimal("101.1"),
            spread_pct=Decimal("0.09896"),
        )

    def fetch_microstructure(
        self, *, symbol: str, depth: int, trades: int
    ) -> MarketMicrostructure:
        del depth, trades
        return MarketMicrostructure(
            symbol=symbol,
            source=self.source_name,
            source_label=self.source_label,
            state=MicrostructureState.READY,
            is_live=True,
            refreshed_at=self.server_time,
            source_time=self.server_time,
        )

    def close(self) -> None:
        pass


class FailingClient(FakeClient):
    def fetch_server_time(self) -> datetime:
        raise BinancePublicDataError("public feed unavailable")


class FailingAfterTimeClient(FakeClient):
    source_name = "BROKEN_SOURCE"
    source_label = "损坏的行情源"

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        raise BinancePublicDataError("kline endpoint unavailable")


def _service(path: Path, client: FakeClient, observer: Observer) -> MarketDataService:
    database = Database(path)
    database.migrate()
    return MarketDataService(
        database=database,
        client=client,  # type: ignore[arg-type]
        observer=observer,
        enabled=True,
        poll_seconds=60,
    )


def test_refresh_persists_warm_closed_klines_and_allows_signals(tmp_path: Path) -> None:
    server_time = datetime(2026, 1, 1, 12, 0, 10, tzinfo=UTC)
    observer = Observer()
    service = _service(tmp_path / "market.db", FakeClient(server_time), observer)

    overview = service.refresh_once()

    assert overview.state == "READY"
    assert overview.signals_allowed is True
    assert {item.interval: item.stored_closed_count for item in overview.klines} == {
        "1m": 500,
        "1h": 500,
        "4h": 400,
    }
    assert observer.ready is True


def test_refresh_failure_is_explicit_and_blocks_signals(tmp_path: Path) -> None:
    server_time = datetime(2026, 1, 1, 12, 0, 10, tzinfo=UTC)
    observer = Observer()
    service = _service(tmp_path / "market.db", FailingClient(server_time), observer)

    overview = service.refresh_once()

    assert overview.state == "DEGRADED"
    assert overview.signals_allowed is False
    assert overview.quality_issues == ("PUBLIC_MARKET_DATA_UNAVAILABLE",)
    assert observer.ready is False


def test_complete_refresh_fails_over_without_mixing_sources(tmp_path: Path) -> None:
    server_time = datetime(2026, 1, 1, 12, 0, 10, tzinfo=UTC)
    observer = Observer()
    provider = FallbackMarketProvider(
        [FailingAfterTimeClient(server_time), FakeClient(server_time)]  # type: ignore[list-item]
    )
    service = _service(tmp_path / "market.db", provider, observer)  # type: ignore[arg-type]

    overview = service.refresh_once()

    assert overview.state == "READY"
    assert overview.data_mode == "BINANCE_USDM"
    assert overview.feed_kind == "REAL"
    assert overview.is_live is True
    assert overview.provider_failures
    assert overview.provider_failures[0].startswith("BROKEN_SOURCE:")


def test_synthetic_feed_is_usable_for_practice_but_not_reported_as_realtime(
    tmp_path: Path,
) -> None:
    observer = Observer()
    provider = FallbackMarketProvider([SyntheticMarketClient()])
    service = _service(tmp_path / "market.db", provider, observer)  # type: ignore[arg-type]

    overview = service.refresh_once()

    assert overview.state == "READY"
    assert overview.signals_allowed is True
    assert overview.feed_kind == "SYNTHETIC"
    assert overview.is_live is False
    assert observer.ready is False
