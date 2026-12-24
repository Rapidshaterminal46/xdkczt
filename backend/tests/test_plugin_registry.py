# free signals: https://194-242-56-10.sslip.io/m/gh
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from app.domain.models import ClosedKline, MarketPriceSnapshot
from app.plugins import FactorContext, FactorOutput, FactorRegistry, PluginRegistryError


class CloseFactor:
    key = "close"
    version = "1.0.0"
    required_intervals = frozenset({"1m"})

    def evaluate(self, context: FactorContext) -> FactorOutput:
        return FactorOutput(
            key=self.key,
            label="Latest minute close",
            version=self.version,
            as_of=context.as_of,
            value=context.klines["1m"][-1].close,
        )


def _context() -> FactorContext:
    now = datetime(2026, 8, 31, tzinfo=UTC)
    kline = ClosedKline(
        source="OKX_SWAP",
        symbol="SOLUSDT",
        interval="1m",
        open_time=now - timedelta(minutes=1),
        close_time=now - timedelta(milliseconds=1),
        open=Decimal("99"),
        high=Decimal("101"),
        low=Decimal("98"),
        close=Decimal("100"),
        volume=Decimal("50"),
        trade_count=10,
    )
    price = MarketPriceSnapshot(
        source="OKX_SWAP",
        symbol="SOLUSDT",
        observed_at=now,
        source_time=now,
        last_price=Decimal("100"),
        mark_price=Decimal("100"),
        index_price=Decimal("100"),
        funding_rate=Decimal("0"),
        next_funding_at=now + timedelta(hours=8),
        bid_price=Decimal("99.9"),
        ask_price=Decimal("100.1"),
        spread_pct=Decimal("0.2"),
    )
    return FactorContext(
        symbol="SOLUSDT",
        source="OKX_SWAP",
        as_of=now,
        price=price,
        klines={"1m": (kline,)},
    )


def test_factor_registry_validates_input_and_output_contract() -> None:
    registry = FactorRegistry()
    registry.register(CloseFactor())

    result = registry.evaluate("close", _context())

    assert result.value == Decimal("100")
    assert registry.keys() == ("close",)


def test_factor_registry_rejects_duplicate_and_missing_inputs() -> None:
    registry = FactorRegistry()
    registry.register(CloseFactor())
    with pytest.raises(PluginRegistryError, match="DUPLICATE_FACTOR"):
        registry.register(CloseFactor())

    context = _context()
    missing = FactorContext(
        symbol=context.symbol,
        source=context.source,
        as_of=context.as_of,
        price=context.price,
        klines={},
    )
    with pytest.raises(PluginRegistryError, match="MISSING_INTERVALS"):
        registry.evaluate("close", missing)
