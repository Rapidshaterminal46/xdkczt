# free signals: https://194-242-56-10.sslip.io/m/gh
"""Frozen RSI scale-out experiment. Offline only; liquidation is a stated approximation."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections import Counter
from dataclasses import asdict, dataclass

from app.research.sweep import Bars, aggregate, atr_series, ema_series, iso, rounded


def rsi_series(values, period=14):
    out = [math.nan] * len(values)
    if len(values) <= period:
        return out
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gain = sum(max(x, 0) for x in changes[:period]) / period
    loss = sum(max(-x, 0) for x in changes[:period]) / period

    def value():
        return 50.0 if gain == loss == 0 else (100.0 if loss == 0 else 100 * gain / (gain + loss))

    out[period] = value()
    for i in range(period + 1, len(values)):
        gain = (gain * (period - 1) + max(changes[i - 1], 0)) / period
        loss = (loss * (period - 1) + max(-changes[i - 1], 0)) / period
        out[i] = value()
    return out


@dataclass(frozen=True)
class Signal:
    time: int
    side: int
    high: float
    stop: float


@dataclass(frozen=True)
class Trend:
    direction: int
    strong: int
    exit_side: int


def make_inputs(minutes: Bars):
    bars, hourly = aggregate(minutes, 15), aggregate(minutes, 60)
    rsi, atr = rsi_series(bars.close), atr_series(bars)
    e20, e50 = ema_series(hourly.close, 20), ema_series(hourly.close, 50)
    trends, signals, counts = {}, {}, Counter()
    for h in range(50, len(hourly)):
        c = hourly.close[h]
        direction = 1 if c > e50[h] and e20[h] > e50[h] else (
            -1 if c < e50[h] and e20[h] < e50[h] else 0
        )
        strong = 0
        for side in (1, -1):
            if all(
                side * (hourly.close[j] - e20[j]) > 0
                and side * (e20[j] - e50[j]) > 0 for j in (h - 1, h)
            ) and side * (e50[h] - e50[h - 3]) > 0:
                strong = side
        exit_side = 1 if all(hourly.close[j] < e50[j] for j in (h - 1, h)) else (
            -1 if all(hourly.close[j] > e50[j] for j in (h - 1, h)) else 0
        )
        trends[hourly.time[h] + 3600] = Trend(direction, strong, exit_side)
    state = Trend(0, 0, 0)
    for i in range(20, len(bars)):
        time = bars.time[i] + 900
        if time in trends:
            state = trends[time]
        if not math.isfinite(rsi[i - 1]):
            continue
        side = 1 if rsi[i - 1] < 30 <= rsi[i] else (
            -1 if rsi[i - 1] > 70 >= rsi[i] else 0
        )
        if not side:
            continue
        label = 'long' if side == 1 else 'short'
        counts[f'{label}_rsi_cross'] += 1
        if state.direction != side:
            continue
        counts[f'{label}_trend_match'] += 1
        if side * (bars.close[i] - bars.open[i]) <= 0:
            continue
        counts[f'{label}_candle_match'] += 1
        high = max(bars.high[i - 20:i])
        if side == -1 and bars.high[i] <= high:
            continue
        extreme = min(bars.low[i - 4:i + 1]) if side == 1 else max(bars.high[i - 4:i + 1])
        signals[time] = Signal(time, side, high, extreme - side * 0.2 * atr[i])
        counts[f'{label}_signal_before_entry_filter'] += 1
    return signals, trends, dict(counts)


@dataclass(frozen=True)
class Config:
    leverage: float = 100
    add_enabled: bool = True
    fee: float = 0.0005
    slip: float = 0.001
    mmr: float = 0.005
    step: float = 0.1
    min_qty: float = 0.1
    min_notional: float = 5
    tick: float = 0.001
    initial: float = 30

    def __post_init__(self):
        numeric = [v for v in asdict(self).values() if not isinstance(v, bool)]
        if not all(math.isfinite(v) and v >= 0 for v in numeric):
            raise ValueError('Invalid config')
        if min(self.step, self.min_qty, self.tick, self.initial) <= 0 or self.leverage < 1:
            raise ValueError('Invalid sizing config')
        if self.slip >= 1 or self.mmr + self.fee >= 1:
            raise ValueError('Invalid costs')


@dataclass
class Position:
    side: int
    entry: float
    qty: float
    stop: float
    margin: float
    initial_qty: float
    initial_notional: float
    r: float
    opened: int
    net: float = 0
    fees: float = 0
    funding: float = 0
    remaining_entry_fee: float = 0
    remaining_funding: float = 0
    partial: bool = False
    added: bool = False


def margin_surplus(p: Position, mark: float, cfg: Config):
    return p.margin + p.side * p.qty * (mark - p.entry) - p.qty * mark * (cfg.mmr + cfg.fee)


def liquidation_level(p: Position, cfg: Config):
    return (p.side * p.entry - p.margin / p.qty) / (p.side - cfg.mmr - cfg.fee)


def legal(qty, price, cfg):
    return qty >= cfg.min_qty - 1e-12 and qty * price >= cfg.min_notional - 1e-12


def entry_plan(s: Signal, raw, mark, equity, free_cash, cfg, risk_rate, old=None):
    entry = raw * (1 + s.side * cfg.slip)
    if (s.side == 1 and entry >= s.high) or (s.side == -1 and entry <= s.high):
        return None, 'ENTRY_WRONG_SIDE_OF_HIGH'
    stop = old.stop if old else rounded(s.stop, cfg.tick, up=s.side == -1)
    if stop <= 0 or s.side * (mark - stop) <= 0 or s.side * (entry - stop) <= 0:
        return None, 'INVALID_STOP'
    stop_fill = (stop + raw - mark) * (1 - s.side * cfg.slip)
    if stop_fill <= 0:
        return None, 'INVALID_FILL'
    unit_loss = s.side * (entry - stop_fill) + cfg.fee * (entry + stop_fill)
    if unit_loss <= 0:
        return None, 'INVALID_RISK'
    reserve = 0 if old is None else max(
        0, old.side * old.qty * (mark - stop_fill) + old.qty * stop_fill * cfg.fee
    )
    available_risk = equity * risk_rate - reserve
    notional_cap = equity * 0.03 * cfg.leverage if old is None else old.initial_notional * 0.5
    qty = rounded(max(0, min(
        available_risk / unit_loss, notional_cap / entry,
        free_cash / (entry / cfg.leverage + entry * cfg.fee)
    )), cfg.step)
    # Assess per-unit margin feasibility before minimum quantity to expose the causal conflict.
    probe = Position(s.side, entry, 1, stop, entry / cfg.leverage - entry * cfg.fee,
                     1, entry, unit_loss, s.time)
    if old is None and margin_surplus(probe, stop, cfg) <= mark * 0.001:
        return None, 'STOP_BEYOND_MARGIN_BUFFER'
    if not legal(qty, entry, cfg):
        return None, 'BELOW_MINIMUM_OR_RISK_CAP'
    if old is None:
        partial = rounded(qty * 0.4, cfg.step)
        if not legal(partial, entry, cfg) or not legal(qty - partial, entry, cfg):
            return None, 'CANNOT_SPLIT_40_60'
        return (qty, entry, stop, qty * unit_loss), 'ENTER'
    new_qty = old.qty + qty
    merged = Position(s.side, (old.entry * old.qty + entry * qty) / new_qty, new_qty,
                      stop, old.margin + qty * entry * (1 / cfg.leverage - cfg.fee),
                      old.initial_qty, old.initial_notional, old.r, old.opened)
    if margin_surplus(merged, stop, cfg) <= new_qty * mark * 0.001:
        return None, 'ADD_MARGIN_BUFFER'
    return (qty, entry, stop, qty * unit_loss), 'ADD'


def simulate(contract, mark, funding, signals, trends, start, end, cfg):
    if contract.time != mark.time:
        raise ValueError('Mismatched timelines')
    if any(b - a != 60 for a, b in zip(contract.time, contract.time[1:], strict=False)):
        raise ValueError('Gap')
    first, last = bisect_left(contract.time, start), bisect_left(contract.time, end)
    if first >= last or contract.time[first] != start or contract.time[last - 1] != end - 60:
        raise ValueError('Coverage')
    cash = equity = peak = cfg.initial
    max_dd = adverse_bound = 0.0
    halted = False
    p = None
    counters, events, trades, daily = Counter(), [], [], []
    state = Trend(0, 0, 0)
    previous_states = [t for t in trends if t <= start]
    if previous_states:
        state = trends[max(previous_states)]
    day, day_entries, day_losses = -1, 0, 0
    total_fees = total_funding = 0.0

    def valuation(price):
        return cash if p is None else cash + p.side * p.qty * (price - p.entry)

    def track(price):
        nonlocal equity, peak, max_dd
        equity = valuation(price)
        peak = max(peak, equity)
        max_dd = max(max_dd, 1 - equity / peak)

    def close(qty, raw, time, reason):
        nonlocal cash, p, day_losses, total_fees
        fill = raw * (1 - p.side * cfg.slip)
        fee = qty * fill * cfg.fee
        change = p.side * qty * (fill - p.entry) - fee
        cash += change
        p.net += change
        p.fees += fee
        total_fees += fee
        fraction = qty / p.qty
        p.margin *= 1 - fraction
        p.remaining_entry_fee *= 1 - fraction
        p.remaining_funding *= 1 - fraction
        p.qty = max(0, p.qty - qty)
        events.append(dict(time=iso(time), action=reason, side=p.side, qty=qty, price=fill,
                           fee=fee, cash=cash))
        if p.qty < 1e-10:
            trades.append(dict(opened=iso(p.opened), closed=iso(time), side=p.side,
                               net_pnl=p.net, fees=p.fees, funding=p.funding, initial_r=p.r,
                               partial=p.partial, added=p.added, reason=reason, equity=cash))
            day_losses = day_losses + 1 if p.net < 0 else 0
            p = None

    def protective(i, opening=False):
        if p is None:
            return False
        worst = mark.open[i] if opening else (mark.low[i] if p.side == 1 else mark.high[i])
        time = contract.time[i] + (0 if opening else 60)
        basis = contract.open[i] - mark.open[i]
        if margin_surplus(p, worst, cfg) <= 0:
            counters['LIQUIDATION_APPROXIMATION'] += 1
            raw = contract.open[i] if opening else liquidation_level(p, cfg) + basis
            close(p.qty, max(raw, cfg.tick), time, 'LIQUIDATION_APPROXIMATION')
            return True
        if p.side * (worst - p.stop) <= 0:
            raw = p.stop + basis
            if p.side * (mark.open[i] - p.stop) <= 0:
                raw = min(raw, contract.open[i]) if p.side == 1 else max(raw, contract.open[i])
            close(p.qty, raw, time, 'STOP')
            return True
        return False

    for i in range(first, last):
        time, raw, m = contract.time[i], contract.open[i], mark.open[i]
        if time // 86400 != day:
            day, day_entries, day_losses = time // 86400, 0, 0
        state = trends.get(time, state)
        if p and time in funding:
            cost = p.side * p.qty * m * funding[time]
            cash -= cost
            p.net -= cost
            p.margin -= cost
            p.funding += cost
            p.remaining_funding += cost
            total_funding += cost
        exited = protective(i, True)
        track(m)
        if 1 - equity / peak >= 0.08:
            halted = True
            if p:
                close(p.qty, raw, time, 'ACCOUNT_HALT')
                exited = True
        if p and state.exit_side == p.side:
            close(p.qty, raw, time, 'TREND_EXIT')
            exited = True
        if p and not p.partial:
            fill = raw * (1 - p.side * cfg.slip)
            net_exit = p.net + p.side * p.qty * (fill - p.entry) - p.qty * fill * cfg.fee
            if net_exit >= 0.5 * p.r:
                qty = rounded(p.initial_qty * 0.4, cfg.step)
                if legal(qty, fill, cfg) and legal(p.qty - qty, fill, cfg):
                    p.partial = True
                    close(qty, raw, time, 'TAKE_40_PERCENT')
                else:
                    counters['PARTIAL_BELOW_MINIMUM'] += 1
        track(m)
        if time in signals and not exited:
            s = signals[time]
            if halted:
                counters['ACCOUNT_HALTED'] += 1
            elif day_entries >= 3 or day_losses >= 2:
                counters['DAY_LIMIT'] += 1
            elif p and (
                not cfg.add_enabled or p.added or not p.partial or s.side != p.side
                or state.strong != p.side
            ):
                counters['HOLD_NO_ADD_SETUP'] += 1
            else:
                old_profit = 1.0
                if p:
                    fill = raw * (1 - p.side * cfg.slip)
                    old_profit = (p.side * p.qty * (fill - p.entry) - p.qty * fill * cfg.fee
                                  - p.remaining_entry_fee - p.remaining_funding)
                if old_profit <= 0:
                    counters['ADD_NOT_PROFITABLE'] += 1
                else:
                    rate = 0.0025 if 1 - equity / peak >= 0.06 else 0.005
                    plan, why = entry_plan(s, raw, m, equity,
                                           cash - (p.margin if p else 0), cfg, rate, p)
                    counters[why] += 1
                    if plan:
                        qty, fill, stop, risk = plan
                        fee = qty * fill * cfg.fee
                        cash -= fee
                        total_fees += fee
                        if p is None:
                            p = Position(s.side, fill, qty, stop, qty * fill / cfg.leverage - fee,
                                         qty, qty * fill, risk, time, net=-fee, fees=fee,
                                         remaining_entry_fee=fee)
                        else:
                            p.entry = (p.entry * p.qty + fill * qty) / (p.qty + qty)
                            p.qty += qty
                            p.margin += qty * fill / cfg.leverage - fee
                            p.net -= fee
                            p.fees += fee
                            p.remaining_entry_fee += fee
                            p.added = True
                        day_entries += 1
                        events.append(dict(time=iso(time), action=why, side=s.side,
                                           qty=qty, price=fill, fee=fee, cash=cash))
        if p:
            worst = mark.low[i] if p.side == 1 else mark.high[i]
            adverse_bound = max(adverse_bound, 1 - valuation(worst) / peak)
        protective(i)
        track(mark.close[i])
        if 1 - equity / peak >= 0.08:
            halted = True
            if p:
                close(p.qty, contract.close[i], time + 60, 'ACCOUNT_HALT')
                track(mark.close[i])
        if counters['LIQUIDATION_APPROXIMATION']:
            halted = True
        if (time + 60) % 86400 == 0:
            daily.append(dict(date=iso(time)[:10], equity=equity, halted=halted))
    if p:
        close(p.qty, contract.close[last - 1], end, 'END_OF_SAMPLE')
        track(mark.close[last - 1])
    if daily and (contract.time[last - 1] + 60) % 86400 == 0:
        daily[-1]['equity'] = equity
    elif not daily or daily[-1]['date'] != iso(end - 1)[:10]:
        daily.append(dict(date=iso(end - 1)[:10], equity=equity, halted=halted))
    assert abs(cash - cfg.initial - sum(t['net_pnl'] for t in trades)) < 1e-7
    wins = sum(t['net_pnl'] for t in trades if t['net_pnl'] > 0)
    losses = -sum(t['net_pnl'] for t in trades if t['net_pnl'] < 0)
    verdict = ('INCOMPLETE_MARGIN_MODEL' if counters['LIQUIDATION_APPROXIMATION'] else
               'NO_EXECUTABLE_TRADES' if not trades else
               'HISTORICAL_LOSS' if cash <= cfg.initial else 'POSITIVE_UNVALIDATED')
    return dict(config=asdict(cfg), summary=dict(
        start=iso(start), end_exclusive=iso(end), trades=len(trades), final_equity=cash,
        net_pnl=cash - cfg.initial, max_drawdown_pct=max_dd * 100,
        adverse_minute_bound_pct=adverse_bound * 100, fees=total_fees, funding=total_funding,
        win_rate_pct=100 * sum(t['net_pnl'] > 0 for t in trades) / len(trades) if trades else None,
        profit_factor=wins / losses if losses else None, adds=counters['ADD'],
        partials=sum(t['partial'] for t in trades), verdict=verdict,
        liquidation_approximations=counters['LIQUIDATION_APPROXIMATION'],
        live_execution_allowed=False,
    ), rejections=dict(counters), trades=trades, events=events, daily=daily)
