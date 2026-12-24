# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.domain.models import ClosedKline, MarketPriceSnapshot
from app.services.replay_market import ReplayMarketClient


def _write_replay(path: Path, *, source: str, eligible: bool) -> None:
    now = datetime(2026, 1, 1, 12, tzinfo=UTC)
    kline = ClosedKline(
        source=source,
        symbol="SOLUSDT",
        interval="1h",
        open_time=now - timedelta(hours=1),
        close_time=now - timedelta(milliseconds=1),
        open=Decimal("100"),
        high=Decimal("102"),
        low=Decimal("99"),
        close=Decimal("101"),
        volume=Decimal("1000"),
        trade_count=100,
    )
    snapshot = MarketPriceSnapshot(
        source=source,
        symbol="SOLUSDT",
        observed_at=now,
        source_time=now,
        last_price=Decimal("101"),
        mark_price=Decimal("101"),
        index_price=Decimal("101"),
        funding_rate=Decimal("0.0001"),
        next_funding_at=now + timedelta(hours=8),
        bid_price=Decimal("100.99"),
        ask_price=Decimal("101.01"),
        spread_pct=Decimal("0.0198"),
    )
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "origin_source": source,
                "evaluation_eligible": eligible,
                "server_time": now.isoformat(),
                "snapshot": snapshot.model_dump(mode="json"),
                "klines": {"1h": [kline.model_dump(mode="json")]},
            }
        ),
        encoding="utf-8",
    )


def test_synthetic_replay_remains_practice_only_and_is_labeled(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.json"
    _write_replay(path, source="SYNTHETIC_DEMO", eligible=False)
    client = ReplayMarketClient(path)
    server_time = client.fetch_server_time()

    snapshot = client.fetch_price_snapshot(symbol="SOLUSDT")
    klines = client.fetch_closed_klines(
        symbol="SOLUSDT", interval="1h", limit=10, server_time=server_time
    )

    assert client.evaluation_eligible is False
    assert client.source_name == "HISTORICAL_REPLAY:SYNTHETIC_DEMO"
    assert snapshot.source == client.source_name
    assert klines[0].source == client.source_name


def test_verified_real_replay_can_be_evaluation_eligible(tmp_path: Path) -> None:
    path = tmp_path / "real.json"
    _write_replay(path, source="BINANCE_USDM", eligible=True)
    client = ReplayMarketClient(path)

    client.fetch_server_time()

    assert client.evaluation_eligible is True
    assert client.source_label == "历史数据回放 · BINANCE_USDM"
