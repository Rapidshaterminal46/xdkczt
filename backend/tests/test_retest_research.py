import math
from dataclasses import replace

import pytest
from app.research.retest import (
    RetestSignal,
    Setup,
    confirmed_pivots,
    generate_retests,
    make_context,
    prefix,
    propose_retest,
    simulate_retests,
)
from app.research.sweep import Bars, Config


def flat(count=300, price=100):
    bars = Bars()
    for i in range(count):
        bars.append(i * 60, price, price + 0.1, price - 0.1, price, 1)
    return bars


def signal(time=0, side=1, setup_start=None):
    return RetestSignal(
        time=time,
        side=side,
        close=100,
        atr=2,
        stop=99 if side == 1 else 101,
        obstacle=0,
        setup_start=time if setup_start is None else setup_start,
        reclaimed_at=time - 120,
        broken_at=time - 60,
        level=99.5 if side == 1 else 100.5,
        break_level=100,
        sweep_extreme=99.4 if side == 1 else 100.6,
        targets=(104, 110) if side == 1 else (90, 96),
        expires=time + 300,
    )


class FixedContext:
    def __init__(self, side=1):
        self.side = side

    def direction(self, time):
        return self.side


def test_pivots_wait_for_both_right_bars_and_ties_are_not_pivots():
    bars = flat(8)
    bars.high[2], bars.low[2] = 103, 97
    highs, lows = confirmed_pivots(bars)
    assert all(math.isnan(x) for x in highs[:4])
    assert all(math.isnan(x) for x in lows[:4])
    assert highs[4] == 103 and lows[4] == 97
    bars.high[3], bars.low[3] = 103, 97
    highs, lows = confirmed_pivots(bars)
    assert all(math.isnan(x) for x in highs + lows)


def test_context_uses_completed_15m_and_completed_previous_utc_day():
    bars = flat(2 * 1440)
    bars.high[10], bars.low[10] = 120, 80
    context = make_context(bars)
    assert context.index(899) == -1
    assert context.index(900) == 0
    assert not context.levels(0, True)
    assert context.yesterday[1] == (120, 80)
    assert context.yesterday[2] == (100.1, 99.9)


@pytest.mark.parametrize("side", [1, -1])
def test_structure_break_then_subsequent_first_retest(side):
    setup = Setup(side, 0, 300, 99 if side == 1 else 101, 100, 98 if side == 1 else 102, 2)
    close = 100 + side * 0.3
    assert setup.advance(360, 99.9, 100.4, close, 100 - side * 0.1, side) is None
    assert setup.broken == 360  # The breakout candle itself was NOT a retest.
    assert setup.advance(420, 99.9, 100.1, 100, close, side) == "READY"


def test_failed_first_retest_is_terminal_and_break_requires_a_cross():
    setup = Setup(1, 0, 300, 99, 100, 98, 2)
    assert setup.advance(360, 100.1, 100.5, 100.4, 100.3, 1) is None
    assert setup.broken is None  # Already above the level does not count as a new break.
    assert setup.advance(420, 99.9, 100.4, 100.3, 99.9, 1) is None
    assert setup.advance(480, 99.8, 100.2, 99.9, 100.3, 1) == "FIRST_RETEST_FAILED"


def test_waiting_expiry_invalidation_and_direction_have_priority():
    setup = Setup(1, 0, 300, 99, 100, 98, 2)
    assert setup.advance(360, 97, 101, 100.5, 99.9, 1) == "SWEEP_EXTREME_BROKEN"
    assert setup.advance(360, 99, 101, 100.5, 99.9, 0) == "DIRECTION_CHANGED"
    assert setup.advance(1260, 99, 101, 100.5, 99.9, 1) == "BREAK_EXPIRED"
    setup.broken = 360
    assert setup.advance(1020, 99.9, 100.1, 100, 100.3, 1) == "RETEST_EXPIRED"
    assert setup.advance(960, 99.9, 100.1, 100, 100.3, 1) == "READY"


@pytest.mark.parametrize("side", [1, -1])
def test_net_rr_rounding_and_position_budget(side):
    cfg = Config(delay_minutes=1)
    p, reason = propose_retest(signal(side=side), 100, 30, cfg)
    assert reason == "ENTERED"
    assert p.target == (104 if side == 1 else 96)
    assert p.planned_loss <= 0.15
    assert p.quantity == 0.1
    assert p.margin + p.entry_fee <= 30
    assert propose_retest(signal(side=side), 100, 30, replace(cfg, minimum_notional=20))[1] == (
        "BELOW_EXCHANGE_MINIMUM"
    )


def test_near_obstacle_cannot_be_skipped_and_gross_2r_is_not_net_2r():
    cfg = Config(delay_minutes=1, slippage=0)
    near = replace(signal(), targets=(102, 110))
    assert propose_retest(near, 100, 30, cfg)[1] == "NET_REWARD_BELOW_2R"
    assert propose_retest(replace(signal(), targets=()), 100, 30, cfg)[1] == "NO_KNOWN_TARGET"
    assert propose_retest(signal(), 101, 30, cfg)[1] == "OUTSIDE_RETEST_BAND"
    assert propose_retest(signal(), 100, 30, replace(cfg, delay_minutes=5))[1] == "PLAN_EXPIRED"


@pytest.mark.parametrize("side", [1, -1])
def test_time_exit_is_exact_and_does_not_read_future_minute_extremes(side):
    bars, mark = flat(), flat()
    # A stop/target hit AFTER the 120-minute deadline cannot affect the timed exit.
    mark.low[120], mark.high[120] = 90, 110
    result = simulate_retests(
        bars,
        mark,
        {0: 0.01, 7200: 0.001},
        [signal(side=side)],
        FixedContext(side),
        0,
        18000,
        Config(delay_minutes=0, slippage=0),
    )
    trade = result.trades[0]
    assert trade["exit_reason"] == "TIME_LIMIT"
    assert trade["holding_minutes"] == 120
    assert trade["funding_cost"] == pytest.approx(side * 0.01)
    assert trade["net_pnl"] == pytest.approx(-0.01 - side * 0.01)
    assert result.summary["final_equity"] == pytest.approx(30 + trade["net_pnl"])


def test_approval_delay_rejects_prior_invalidation_even_if_price_recovers():
    bars, mark = flat(), flat()
    bars.low[1] = 99.3
    result = simulate_retests(
        bars, mark, {}, [signal()], FixedContext(), 0, 18000, Config(delay_minutes=3)
    )
    assert not result.trades
    assert result.rejections["INVALIDATED_WHILE_WAITING"] == 1


def test_daily_two_entry_limit_and_next_day_reset():
    bars, mark = flat(2880), flat(2880)
    signals = [signal(t) for t in (0, 180, 360, 86400)]
    for i in (0, 3, 6, 1440):
        mark.low[i] = 98
    result = simulate_retests(
        bars, mark, {}, signals, FixedContext(), 0, 172800, Config(delay_minutes=0, slippage=0)
    )
    assert len(result.trades) == 3
    assert result.rejections["DAILY_TRADE_LIMIT"] == 1
    assert [d["entries"] for d in result.daily] == [2, 1]


def test_setup_started_while_holding_is_not_queued():
    bars, mark = flat(), flat()
    result = simulate_retests(
        bars,
        mark,
        {},
        [signal(), signal(7380, setup_start=60)],
        FixedContext(),
        0,
        18000,
        Config(delay_minutes=0, slippage=0),
    )
    assert len(result.trades) == 1
    assert result.rejections["SETUP_WHILE_HOLDING"] == 1


def test_mark_only_stop_first_and_adverse_gap_fill():
    bars, mark = flat(), flat()
    bars.low[0] = 90  # Contract alone does not trigger protection.
    mark.low[1], mark.high[1] = 90, 110
    bars.open[1] = mark.open[1] = 98
    result = simulate_retests(
        bars, mark, {}, [signal()], FixedContext(), 0, 18000, Config(delay_minutes=0, slippage=0)
    )
    assert result.trades[0]["exit_reason"] == "STOP"
    assert result.trades[0]["exit"] == 98
    assert result.trades[0]["holding_minutes"] == 2
    assert result.summary["both_touch_stop_first"] == 1


def test_signal_prefix_invariance_on_constructed_reclaim_break_retest():
    bars = Bars()
    for i in range(1500):
        p = 100 + i * 0.001
        lo, high, close = p - 0.01, p + 0.01, p
        if i == 800:
            lo = 100.4  # 15m pivot confirmed only at minute 840.
        if i == 848:
            high = 102  # Micro high known before the later support sweep.
        if i == 860:
            lo = 100.3
        if i == 867:
            high, close = 102.15, 102.1
        if i == 868:
            p, lo, high, close = 102.02, 101.99, 102.05, 102.02
        bars.append(i * 60, p, high, lo, close, 1)
    full, audit, _ = generate_retests(bars)
    # Exercise a real pipeline, not merely an empty prefix equality.
    assert full and full[0].time == 869 * 60
    assert full[0].break_level == 102
    assert full[0].level == 100.4
    for count in (839, 865, 869, 1007):
        early, early_audit, _ = generate_retests(prefix(bars, count))
        assert early == [s for s in full if s.time <= count * 60]
        assert early_audit == [a for a in audit if a["finished"] <= count * 60]


def test_bad_timeline_fails_closed():
    bars = flat()
    bars.time[20] += 60
    with pytest.raises(ValueError):
        generate_retests(bars)
