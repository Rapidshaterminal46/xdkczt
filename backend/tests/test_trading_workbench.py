# free signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.config import AppConfig
from app.domain.models import ClosedKline
from app.main import create_app
from app.services.indicators import calculate_indicators
from fastapi.testclient import TestClient


def _bars(interval: str, count: int) -> list[ClosedKline]:
    hours = 1 if interval == "1h" else 4
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows: list[ClosedKline] = []
    for index in range(count):
        price = Decimal("100") + Decimal(index) * Decimal("0.1")
        open_time = start + timedelta(hours=hours * index)
        rows.append(
            ClosedKline(
                source="TEST",
                symbol="SOLUSDT",
                interval=interval,
                open_time=open_time,
                close_time=open_time + timedelta(hours=hours) - timedelta(milliseconds=1),
                open=price,
                high=price + Decimal("1"),
                low=price - Decimal("1"),
                close=price + Decimal("0.2"),
                volume=Decimal("1000"),
                trade_count=10,
            )
        )
    return rows


def test_indicators_exclude_signal_bar_from_channel_and_volume_average() -> None:
    one_hour = _bars("1h", 100)
    prior_high = max(item.high for item in one_hour[-21:-1])
    one_hour[-1] = one_hour[-1].model_copy(
        update={
            "high": prior_high + Decimal("5"),
            "close": prior_high + Decimal("4"),
            "volume": Decimal("2000"),
        }
    )

    result = calculate_indicators(one_hour, _bars("4h", 240))

    assert result.donchian_high_20 == prior_high
    assert result.volume_sma_20 == Decimal("1000")
    assert result.volume_ratio == Decimal("2")


def test_synthetic_desktop_workbench_is_functional_but_not_evaluation_eligible(
    tmp_path: Path,
) -> None:
    config = AppConfig(
        database_path=tmp_path / "paper.db",
        market_data_mode="SYNTHETIC",
        market_data_poll_seconds=3600,
    )
    with TestClient(create_app(config)) as client:
        market_response = client.post("/api/v1/market/refresh")
        microstructure_response = client.get("/api/v1/market/microstructure")
        workbench_response = client.get("/api/v1/workbench")
        proposal = workbench_response.json()["active_proposal"]
        approval_response = client.post(
            f"/api/v1/proposals/{proposal['proposal_id']}/decision",
            json={"approve": True, "confirmation_text": "确认模拟开仓"},
        )
        approved_workbench = client.get("/api/v1/workbench")
        backtest_response = client.post("/api/v1/backtests", json={})

    assert market_response.status_code == 200
    assert market_response.json()["data_mode"] == "SYNTHETIC_DEMO"
    assert market_response.json()["evaluation_eligible"] is False
    assert microstructure_response.status_code == 200
    assert microstructure_response.json()["state"] == "UNSUPPORTED"
    assert microstructure_response.json()["bids"] == []
    assert workbench_response.status_code == 200
    assert len(workbench_response.json()["accounts"]) == 3
    assert workbench_response.json()["decision"]["decision"] == "LONG"
    assert workbench_response.json()["active_proposal"]["status"] == "PENDING"
    assert approval_response.status_code == 200
    assert approval_response.json()["status"] == "APPROVED"
    assert {item["account_id"] for item in approved_workbench.json()["positions"]} == {
        "SYSTEM_SHADOW",
        "USER_PAPER",
    }
    assert backtest_response.status_code == 200
    assert backtest_response.json()["eligible_for_promotion"] is False
