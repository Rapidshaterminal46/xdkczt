# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from dataclasses import replace

import pytest
from app.research.rsi_scaleout import (
    Config,
    Position,
    Signal,
    Trend,
    entry_plan,
    liquidation_level,
    make_inputs,
    margin_surplus,
    rsi_series,
    simulate,
)
from app.research.sweep import Bars


def bars(prices):
    result = Bars()
    for i, price in enumerate(prices):
        result.append(i * 60, price, price + 0.01, price - 0.01, price, 1)
    return result


def test_rsi_wilder_and_prefix():
    assert rsi_series(list(range(1, 31)))[-1] == 100
    assert rsi_series(list(range(31, 0, -1)))[-1] == 0
    assert rsi_series([100] * 30)[-1] == 50
    prices = [100 + i % 7 for i in range(100)]
    assert rsi_series(prices)[:70][14:] == rsi_series(prices[:70])[14:]


def test_future_bars_cannot_change_past_signals_or_trends():
    prices = [100 + (i % 900) * 0.01 for i in range(7200)]
    short = make_inputs(bars(prices[:6000]))
    long = make_inputs(bars(prices))
    for index in (0, 1):
        assert short[index] == {t: value for t, value in long[index].items() if t <= 6000 * 60}


def test_100x_rejects_stop_before_sizing_and_10x_can_enter():
    signal = Signal(0, 1, 110, 98)
    cfg = Config(initial=300, step=0.01, min_qty=0.01, min_notional=0)
    assert entry_plan(signal, 100, 100, 300, 300, cfg, 0.005)[1] == "STOP_BEYOND_MARGIN_BUFFER"
    plan, why = entry_plan(signal, 100, 100, 300, 300, replace(cfg, leverage=10), 0.005)
    assert why == "ENTER"
    assert plan[3] <= 1.5
    assert plan[0] * plan[1] / 10 <= 9


@pytest.mark.parametrize("side", [1, -1])
def test_liquidation_threshold_and_margin_monotonicity(side):
    cfg = Config()
    p = Position(side, 100, 1, 99 if side == 1 else 101, 0.95, 1, 100, 0.2, 0)
    level = liquidation_level(p, cfg)
    assert margin_surplus(p, level, cfg) == pytest.approx(0)
    assert margin_surplus(p, level + side * 0.01, cfg) > 0
    assert margin_surplus(p, level - side * 0.01, cfg) < 0


def test_partial_add_funding_and_ledger():
    data = bars([100, 101, 101, 101, 101, 101])
    cfg = Config(initial=300, leverage=10, fee=0, slip=0, min_notional=0, step=0.01, min_qty=0.01)
    signals = {0: Signal(0, 1, 110, 98), 120: Signal(120, 1, 110, 98)}
    trends = {0: Trend(1, 1, 0), 240: Trend(-1, -1, 1)}
    result = simulate(data, data, {0: 0.1, 180: 0.001}, signals, trends, 0, 360, cfg)
    assert result["summary"]["partials"] == 1
    assert result["summary"]["adds"] == 1
    events = result["events"]
    assert [e["action"] for e in events] == ["ENTER", "TAKE_40_PERCENT", "ADD", "TREND_EXIT"]
    opened, part, added = (events[i]["qty"] for i in range(3))
    assert part == pytest.approx(opened * 0.4)
    funding = (opened - part + added) * 101 * 0.001
    assert result["summary"]["funding"] == pytest.approx(funding)
    assert result["summary"]["net_pnl"] == pytest.approx(opened - funding)
    no_add = simulate(data, data, {}, signals, trends, 0, 360, replace(cfg, add_enabled=False))
    assert no_add["summary"]["adds"] == 0


def test_no_future_high_used_to_take_profit_and_stop_gap():
    data = bars([100, 97])
    data.high[0] = 110
    cfg = Config(initial=300, leverage=10, fee=0, slip=0, min_notional=0, step=0.01, min_qty=0.01)
    result = simulate(data, data, {}, {0: Signal(0, 1, 110, 98)}, {}, 0, 120, cfg)
    assert result["summary"]["partials"] == 0
    assert result["events"][-1]["action"] == "STOP"
    assert result["events"][-1]["price"] == 97


def test_split_minimum_and_wrong_high():
    cfg = Config(leverage=10)
    signal = Signal(0, 1, 110, 99.9)
    assert entry_plan(signal, 100, 100, 30, 30, cfg, 0.005)[1] == "BELOW_MINIMUM_OR_RISK_CAP"
    assert entry_plan(signal, 100, 100, 40, 40, cfg, 0.005)[1] == "CANNOT_SPLIT_40_60"
    signal = Signal(0, -1, 101, 102)
    assert entry_plan(signal, 100, 100, 30, 30, cfg, 0.005)[1] == "ENTRY_WRONG_SIDE_OF_HIGH"


def test_missing_minute_fails_closed():
    data = bars([100, 100])
    data.time[1] = 120
    with pytest.raises(ValueError, match="Gap"):
        simulate(data, data, {}, {}, {}, 0, 180, Config())
