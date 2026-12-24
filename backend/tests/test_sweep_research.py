from dataclasses import replace
from decimal import Decimal

import pytest
from app.research.archive import epoch
from app.research.sweep import (
    Bars,
    Config,
    Signal,
    aggregate,
    atr_series,
    ema_series,
    generate_signals,
    propose,
    protective_exit,
    simulate,
)
from app.services.indicators import ema


def flat(count=10, price=100.0):
    bars = Bars()
    for i in range(count):
        bars.append(i * 60, price, price + 0.1, price - 0.1, price, 1)
    return bars


def long_signal(time=0):
    return Signal(time, 1, 100, 2, 99, 110)


def test_funding_millisecond_jitter_is_normalized_only_for_funding():
    assert epoch("1722585600001", funding=True) == 1722585600
    with pytest.raises(ValueError):
        epoch("1722585600001")


def test_rounding_preserves_risk_and_minimum_does_not_inflate_position():
    cfg = Config(delay_minutes=0)
    p, status = propose(long_signal(), 100, 30, cfg)
    assert status == "ENTERED"
    assert p.quantity == 0.1
    assert p.planned_loss <= 0.15
    assert p.margin + p.entry_fee <= 30
    assert propose(long_signal(), 100, 30, replace(cfg, minimum_notional=20))[1] == (
        "BELOW_EXCHANGE_MINIMUM"
    )


def test_chase_expiry_stop_and_obstacle_rejections():
    cfg = Config()
    assert propose(long_signal(), 101, 30, cfg)[1] == "PRICE_MOVED"
    assert propose(long_signal(), 100, 30, replace(cfg, delay_minutes=15))[1] == "EXPIRED"
    assert propose(replace(long_signal(), stop=101), 100, 30, cfg)[1] == "INVALID_STOP"
    assert propose(replace(long_signal(), obstacle=101), 100, 30, cfg)[1] == "TARGET_OBSTRUCTED"


def test_mark_not_contract_triggers_stop_and_both_touch_is_stop_first():
    contract, mark = flat(), flat()
    p, _ = propose(long_signal(), 100, 30, Config(delay_minutes=0))
    contract.low[0] = 90
    assert protective_exit(p, contract, mark, 0) is None
    mark.low[0], mark.high[0] = 98, 104
    _, reason, both = protective_exit(p, contract, mark, 0)
    assert reason == "STOP"
    assert both


def test_gap_cannot_fill_at_stale_stop():
    contract, mark = flat(), flat()
    p, _ = propose(long_signal(), 100, 30, Config(delay_minutes=0))
    contract.open[0] = mark.open[0] = 95
    mark.low[0] = 94
    assert protective_exit(p, contract, mark, 0)[0] == 95


@pytest.mark.parametrize("side", [1, -1])
def test_funding_sign_entry_boundary_and_ledger_reconciliation(side):
    bars, mark = flat(), flat()
    signal = Signal(0, side, 100, 2, 99 if side == 1 else 101, 110 if side == 1 else 90)
    cfg = Config(delay_minutes=0, slippage=0)
    result = simulate(bars, mark, {0: 0.01, 60: 0.001}, [signal], 0, 600, cfg)
    t = result.trades[0]
    assert t["funding_cost"] == pytest.approx(side * 0.01)
    assert t["net_pnl"] == pytest.approx(-0.01 - side * 0.01)
    assert result.summary["final_equity"] == pytest.approx(30 + t["net_pnl"])
    assert t["exit_reason"] == "END_OF_SAMPLE"


def test_manual_delay_rechecks_actual_entry_and_cannot_enter_before_approval():
    bars, mark = flat(20), flat(20)
    result = simulate(bars, mark, {}, [long_signal()], 0, 1200, Config(delay_minutes=5))
    assert result.trades[0]["opened_at"] == "1970-01-01T00:05:00+00:00"
    bars.open[5] = 103
    rejected = simulate(bars, mark, {}, [long_signal()], 0, 1200, Config(delay_minutes=5))
    assert rejected.rejections == {"PRICE_MOVED": 1}
    assert not rejected.trades


def test_daily_halt_is_latched_after_gap_and_does_not_disable_exit():
    bars, mark = flat(), flat()
    for data in (bars, mark):
        data.open[1] = data.close[1] = 90
        data.high[1], data.low[1] = 90.1, 89.9
    result = simulate(
        bars,
        mark,
        {},
        [long_signal(), long_signal(120)],
        0,
        600,
        Config(delay_minutes=0, slippage=0),
    )
    assert result.summary["daily_halts"] == 1
    assert result.rejections["DAILY_HALT"] == 1
    assert len(result.trades) == 1
    assert result.trades[0]["exit_reason"] == "STOP"


def test_short_gap_and_stop_first_are_symmetric():
    bars, mark = flat(), flat()
    p, _ = propose(Signal(0, -1, 100, 2, 101, 90), 100, 30, Config())
    mark.high[0], mark.low[0] = 105, 95
    assert protective_exit(p, bars, mark, 0)[1:] == ("STOP", True)
    bars.open[0] = mark.open[0] = 110
    assert protective_exit(p, bars, mark, 0)[0] == 110


def test_aggregation_does_not_silently_bridge_gaps_or_partial_windows():
    bars = flat(60)
    assert len(aggregate(bars, 15)) == 4
    bars.time[20] += 60
    with pytest.raises(ValueError):
        aggregate(bars, 15)
    with pytest.raises(ValueError):
        aggregate(flat(59), 60)


def test_indicator_matches_existing_ema_and_known_atr():
    bars = flat(60)
    expected = float(ema([Decimal(str(x)) for x in bars.close], 20))
    assert ema_series(bars.close, 20)[-1] == pytest.approx(expected)
    assert atr_series(bars)[-1] == pytest.approx(0.2)


def test_signals_are_prefix_invariant_and_use_closed_hour_only():
    bars = Bars()
    count = 210 * 60 + 15
    for i in range(count):
        price = 100 + i * 0.001
        special = i >= count - 15
        bars.append(
            i * 60,
            price,
            price + 0.02,
            price - (1 if special else 0.02),
            price + 0.001,
            2 if special else 1,
        )
    before = generate_signals(aggregate_for_test_complete_hours(bars))
    # Run on a complete final hour whose post-signal prices collapse: cannot alter past signals.
    for i in range(count, 211 * 60):
        bars.append(i * 60, 10, 11, 9, 10, 1)
    after = generate_signals(bars)
    eligible = [s for s in after if s.time <= count * 60]
    assert eligible and eligible[-1].side == 1
    assert before == [s for s in after if s.time <= 210 * 3600]
    # Append a future hour with very different prices and compare all prior decisions.
    for i in range(211 * 60, 212 * 60):
        bars.append(i * 60, 1000, 1001, 999, 1000, 1)
    assert after == [s for s in generate_signals(bars) if s.time <= 211 * 3600]


def aggregate_for_test_complete_hours(bars):
    end = len(bars) // 60 * 60
    result = Bars()
    for i in range(end):
        result.append(
            bars.time[i], bars.open[i], bars.high[i], bars.low[i], bars.close[i], bars.volume[i]
        )
    return result


def test_invalid_config_and_mismatched_sources_fail_closed():
    with pytest.raises(ValueError):
        Config(risk_fraction=float("nan"))
    with pytest.raises(ValueError):
        Config(leverage=20)
    bars, mark = flat(), flat()
    mark.time[3] += 60
    with pytest.raises(ValueError):
        simulate(bars, mark, {}, [], 0, 600, Config())
