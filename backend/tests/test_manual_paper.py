from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from app.domain.models import MarketPriceSnapshot
from app.domain.trading import (
    ManualCapitalRequest,
    ManualOrderPriceUpdate,
    ManualOrderRequest,
    ManualOrderStatus,
    ManualOrderType,
    ManualProtectionUpdate,
    Side,
)
from app.persistence.database import Database
from app.services.manual_paper import ManualPaperError, ManualPaperExchange


def _snapshot(source: str = "OKX_SWAP") -> MarketPriceSnapshot:
    now = datetime(2026, 8, 31, 12, 0, tzinfo=UTC)
    return MarketPriceSnapshot(
        source=source,
        symbol="SOLUSDT",
        observed_at=now,
        source_time=now,
        last_price=Decimal("100"),
        mark_price=Decimal("100"),
        index_price=Decimal("100"),
        funding_rate=Decimal("0.0001"),
        next_funding_at=now + timedelta(hours=8),
        bid_price=Decimal("99.95"),
        ask_price=Decimal("100.05"),
        spread_pct=Decimal("0.1"),
    )


def _exchange(path: Path) -> ManualPaperExchange:
    database = Database(path)
    database.migrate()
    exchange = ManualPaperExchange(database)
    exchange.initialize()
    exchange.on_market(_snapshot())
    return exchange


def test_manual_market_order_protection_and_close(tmp_path: Path) -> None:
    exchange = _exchange(tmp_path / "manual.db")
    exchange.set_capital(ManualCapitalRequest(equity="5000").equity)

    order = exchange.submit_order(
        ManualOrderRequest(
            side=Side.LONG,
            order_type=ManualOrderType.MARKET,
            quantity=Decimal("2"),
            leverage=2,
            take_profit=Decimal("110"),
            stop_loss=Decimal("90"),
        )
    )

    assert order.status is ManualOrderStatus.FILLED
    terminal = exchange.snapshot()
    assert terminal.position is not None
    assert terminal.position.source == "OKX_SWAP"
    assert terminal.used_margin > 0
    assert terminal.available_balance < terminal.account.cash_balance

    updated = exchange.update_protection(
        ManualProtectionUpdate(take_profit=Decimal("108"), stop_loss=Decimal("95"))
    )
    assert updated.take_profit == Decimal("108")
    assert updated.stop_loss == Decimal("95")

    closed = exchange.close_position()
    assert closed.status.value == "CLOSED"
    assert exchange.snapshot().position is None


def test_limit_order_can_be_moved_and_cancelled(tmp_path: Path) -> None:
    exchange = _exchange(tmp_path / "limit.db")
    order = exchange.submit_order(
        ManualOrderRequest(
            side=Side.LONG,
            order_type=ManualOrderType.LIMIT,
            quantity=Decimal("1"),
            leverage=1,
            price=Decimal("90"),
        )
    )
    assert order.status is ManualOrderStatus.OPEN

    moved = exchange.move_order(
        order.order_id,
        ManualOrderPriceUpdate(price=Decimal("92")),
    )
    assert moved.price == Decimal("92")
    assert moved.status is ManualOrderStatus.OPEN

    cancelled = exchange.cancel_order(order.order_id)
    assert cancelled.status is ManualOrderStatus.CANCELLED
    assert exchange.snapshot().open_orders == ()


def test_capital_reset_requires_no_open_risk(tmp_path: Path) -> None:
    exchange = _exchange(tmp_path / "capital.db")
    exchange.submit_order(
        ManualOrderRequest(
            side=Side.SHORT,
            order_type=ManualOrderType.STOP_MARKET,
            quantity=Decimal("1"),
            trigger_price=Decimal("90"),
        )
    )

    with pytest.raises(ManualPaperError, match="CANCEL_ORDERS"):
        exchange.set_capital(Decimal("3000"))


def test_position_is_not_marked_with_another_source(tmp_path: Path) -> None:
    exchange = _exchange(tmp_path / "source.db")
    exchange.submit_order(
        ManualOrderRequest(
            side=Side.LONG,
            order_type=ManualOrderType.MARKET,
            quantity=Decimal("1"),
        )
    )
    before = exchange.snapshot().position
    assert before is not None

    exchange.on_market(_snapshot("BINANCE_USDM"))

    after = exchange.snapshot().position
    assert after is not None
    assert after.unrealized_pnl == before.unrealized_pnl
