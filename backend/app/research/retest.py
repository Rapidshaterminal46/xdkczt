"""Closed-bar sweep -> structure break -> first retest, research only.

Independent strategy and ledger: the original sweep experiment stays frozen.
Price containers, causal indicators and conservative protective fills are shared.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import asdict, dataclass

from app.research.sweep import (
    Bars,
    Config,
    Position,
    Result,
    Signal,
    aggregate,
    atr_series,
    ema_series,
    iso,
    protective_exit,
    rounded,
)


def prefix(bars: Bars, count: int) -> Bars:
    return Bars(
        *(
            getattr(bars, name)[:count]
            for name in ("time", "open", "high", "low", "close", "volume")
        )
    )


def confirmed_pivots(bars: Bars) -> tuple[list[float], list[float]]:
    """Latest strict pivot available AFTER each bar closes; never backdate it."""
    highs, lows = [], []
    last_high = last_low = math.nan
    for i in range(len(bars)):
        if i >= 4:
            p = i - 2
            neighbors = (p - 2, p - 1, p + 1, p + 2)
            if all(bars.high[p] > bars.high[j] for j in neighbors):
                last_high = bars.high[p]
            if all(bars.low[p] < bars.low[j] for j in neighbors):
                last_low = bars.low[p]
        highs.append(last_high)
        lows.append(last_low)
    return highs, lows


@dataclass
class Context:
    bars15: Bars
    directions: list[int]
    highs: list[float]
    lows: list[float]
    yesterday: dict[int, tuple[float, float]]

    def index(self, time: int) -> int:
        return bisect_right(self.bars15.time, time - 900) - 1

    def direction(self, time: int) -> int:
        j = self.index(time)
        return self.directions[j] if j >= 0 else 0

    def levels(self, time: int, high: bool) -> tuple[float, ...]:
        j = self.index(time)
        pivot = (self.highs if high else self.lows)[j] if j >= 0 else math.nan
        previous = self.yesterday.get(time // 86400, (math.nan, math.nan))[0 if high else 1]
        return tuple(sorted({v for v in (pivot, previous) if math.isfinite(v)}))


def make_context(bars: Bars) -> Context:
    if not bars.time or bars.time[0] % 86400:
        raise ValueError("Research data must start at a UTC day boundary")
    if any(b - a != 60 for a, b in zip(bars.time, bars.time[1:], strict=False)):
        raise ValueError("Missing minute in research data")
    bars15 = aggregate(prefix(bars, len(bars) // 15 * 15), 15)
    e20, e50 = ema_series(bars15.close, 20), ema_series(bars15.close, 50)
    directions = [
        1 if c > a > b else -1 if c < a < b else 0
        for c, a, b in zip(bars15.close, e20, e50, strict=True)
    ]
    highs, lows = confirmed_pivots(bars15)
    days = aggregate(prefix(bars, len(bars) // 1440 * 1440), 1440)
    yesterday = {t // 86400 + 1: (days.high[j], days.low[j]) for j, t in enumerate(days.time)}
    return Context(bars15, directions, highs, lows, yesterday)


@dataclass(frozen=True)
class RetestSignal(Signal):
    setup_start: int
    reclaimed_at: int
    broken_at: int
    level: float
    break_level: float
    sweep_extreme: float
    targets: tuple[float, ...]
    expires: int


@dataclass
class Setup:
    side: int
    start: int
    reclaimed: int
    level: float
    break_level: float
    extreme: float
    atr: float
    broken: int | None = None

    def advance(
        self,
        time: int,
        low: float,
        high: float,
        close: float,
        previous_close: float,
        direction: int,
    ) -> str | None:
        """Consume one subsequent CLOSED minute, and never reuse its intrabar order."""
        if time <= self.reclaimed:
            return None
        if self.side * direction != 1:
            return "DIRECTION_CHANGED"
        if low < self.extreme if self.side == 1 else high > self.extreme:
            return "SWEEP_EXTREME_BROKEN"
        if self.broken is None:
            if time > self.reclaimed + 900:
                return "BREAK_EXPIRED"
            if (
                self.side * (previous_close - self.break_level) <= 0
                and self.side * (close - self.break_level) > 0
            ):
                self.broken = time
            return None
        if time > self.broken + 600:
            return "RETEST_EXPIRED"
        # Only the FIRST intersection with the frozen band is eligible.
        band = 0.1 * self.atr
        if low <= self.break_level + band and high >= self.break_level - band:
            return "READY" if self.side * (close - self.break_level) >= 0 else "FIRST_RETEST_FAILED"
        return None


def generate_retests(bars: Bars) -> tuple[list[RetestSignal], list[dict], Context]:
    context = make_context(bars)
    bars5 = aggregate(prefix(bars, len(bars) // 5 * 5), 5)
    atr = atr_series(bars5)
    micro_highs, micro_lows = confirmed_pivots(bars)
    signals, audit = [], []
    active: Setup | None = None
    candidate = None
    cross = None

    for i, time in enumerate(bars.time):
        close_time = time + 60
        if time % 300 == 0:
            candidate = cross = None
            # A setup owns its entire 5m window even when canceled mid-window.
            if active is None:
                side = context.direction(time)
                levels = context.levels(time, high=side == -1) if side else ()
                eligible = [v for v in levels if side * (bars.open[i] - v) > 0]
                if eligible:
                    level = min(eligible, key=lambda v: abs(bars.open[i] - v))
                    candidate = (side, level)
        if candidate is not None and cross is None:
            side, level = candidate
            if bars.low[i] < level if side == 1 else bars.high[i] > level:
                micro = (micro_highs if side == 1 else micro_lows)[i - 1] if i else math.nan
                # Record even a missing micro pivot: cannot select a later pivot retrospectively.
                cross = (time, micro)

        if active is not None:
            status = active.advance(
                close_time,
                bars.low[i],
                bars.high[i],
                bars.close[i],
                bars.close[i - 1],
                context.direction(close_time),
            )
            if status:
                row = {
                    **asdict(active),
                    "finished": close_time,
                    "status": status,
                }
                if status == "READY":
                    targets = context.levels(close_time, high=active.side == 1)
                    stop = active.extreme - active.side * 0.2 * active.atr
                    signals.append(
                        RetestSignal(
                            time=close_time,
                            side=active.side,
                            close=bars.close[i],
                            atr=active.atr,
                            stop=stop,
                            obstacle=0.0,
                            setup_start=active.start,
                            reclaimed_at=active.reclaimed,
                            broken_at=active.broken,
                            level=active.level,
                            break_level=active.break_level,
                            sweep_extreme=active.extreme,
                            targets=targets,
                            expires=close_time + 300,
                        )
                    )
                audit.append(row)
                active = None
        if close_time % 300 == 0 and candidate is not None and cross is not None:
            side, level = candidate
            start, micro = cross
            j = i // 5
            if (
                active is None
                and context.direction(close_time) == side
                and side * (bars.close[i] - level) > 0
                and math.isfinite(micro)
                and side * (micro - level) > 0
                and math.isfinite(atr[j])
                and atr[j] > 0
            ):
                active = Setup(
                    side,
                    start,
                    close_time,
                    level,
                    micro,
                    bars5.low[j] if side == 1 else bars5.high[j],
                    atr[j],
                )
    return signals, audit, context


def propose_retest(
    signal: RetestSignal,
    raw_entry: float,
    equity: float,
    cfg: Config,
) -> tuple[Position | None, str]:
    time = signal.time + cfg.delay_minutes * 60
    if time >= signal.expires:
        return None, "PLAN_EXPIRED"
    if equity <= 0:
        return None, "NO_EQUITY"
    side = signal.side
    entry = raw_entry * (1 + side * cfg.slippage)
    if abs(entry - signal.break_level) > 0.1 * signal.atr:
        return None, "OUTSIDE_RETEST_BAND"
    stop = rounded(signal.stop, cfg.price_tick, up=side == -1)
    if stop <= 0 or side * (entry - stop) <= 0:
        return None, "INVALID_STOP"
    targets = [v for v in signal.targets if side * (v - entry) > 0]
    if not targets:
        return None, "NO_KNOWN_TARGET"
    target = rounded(min(targets, key=lambda v: abs(v - entry)), cfg.price_tick, up=side == -1)
    stop_fill = stop * (1 - side * cfg.slippage)
    target_fill = target * (1 - side * cfg.slippage)
    loss = side * (entry - stop_fill) + cfg.fee * (entry + stop_fill)
    reward = side * (target_fill - entry) - cfg.fee * (entry + target_fill)
    if loss <= 0 or reward < 2 * loss:
        return None, "NET_REWARD_BELOW_2R"
    budget = equity * cfg.risk_fraction
    quantity = rounded(
        min(
            budget / loss,
            equity / (entry / cfg.leverage + entry * cfg.fee),
        ),
        cfg.quantity_step,
    )
    if quantity < cfg.minimum_quantity or quantity * entry < cfg.minimum_notional:
        return None, "BELOW_EXCHANGE_MINIMUM"
    return Position(
        signal=signal,
        opened=time,
        entry=entry,
        stop=stop,
        target=target,
        quantity=quantity,
        entry_fee=entry * quantity * cfg.fee,
        risk_budget=budget,
        planned_loss=loss * quantity,
        margin=entry * quantity / cfg.leverage,
        entry_slippage=abs(entry - raw_entry) * quantity,
    ), "ENTERED"


def simulate_retests(
    contract: Bars,
    mark: Bars,
    funding: dict[int, float],
    signals: list[RetestSignal],
    context: Context,
    start: int,
    end: int,
    cfg: Config,
) -> Result:
    """Minute replay; all protective and timed exits remain independent of AI."""
    if len(contract) != len(mark) or contract.time != mark.time:
        raise ValueError("Contract/mark timelines differ")
    if any(b - a != 60 for a, b in zip(contract.time, contract.time[1:], strict=False)):
        raise ValueError("Missing execution minute")
    first, last = bisect_left(contract.time, start), bisect_left(contract.time, end)
    if first >= last or contract.time[first] != start or contract.time[last - 1] != end - 60:
        raise ValueError("Requested interval is not fully covered")
    selected = [s for s in signals if start <= s.setup_start <= s.time < end]
    approved = {s.time + cfg.delay_minutes * 60: s for s in selected}
    if len(approved) != len(selected):
        raise ValueError("Duplicate plan times")
    counters: Counter = Counter()
    trades, daily = [], []
    cash = equity = peak = floor = cfg.initial_equity
    drawdown = adverse_drawdown = fees = funding_total = slippage_total = 0.0
    min_margin_ratio = 1.0
    position: Position | None = None
    day = -1
    day_start = equity
    entries = loss_streak = 0
    last_close = -1
    both_touch = holding_minutes = 0

    def finish(raw: float, when: int, reason: str) -> None:
        nonlocal position, cash, fees, slippage_total, loss_streak, last_close
        assert position is not None
        p = position
        fill = raw * (1 - p.signal.side * cfg.slippage)
        exit_fee = fill * p.quantity * cfg.fee
        gross = p.signal.side * (fill - p.entry) * p.quantity
        net = gross - p.entry_fee - exit_fee - p.funding_cost
        cash += gross - exit_fee
        fees += exit_fee
        slip = p.entry_slippage + abs(fill - raw) * p.quantity
        slippage_total += slip
        loss_streak = loss_streak + 1 if net < 0 else 0
        last_close = when
        trades.append(
            {
                "setup_start": iso(p.signal.setup_start),
                "signal_time": iso(p.signal.time),
                "opened_at": iso(p.opened),
                "closed_at": iso(when),
                "side": "LONG" if p.signal.side == 1 else "SHORT",
                "entry": p.entry,
                "exit": fill,
                "stop": p.stop,
                "target": p.target,
                "quantity": p.quantity,
                "gross_pnl": gross,
                "net_pnl": net,
                "fees": p.entry_fee + exit_fee,
                "funding_cost": p.funding_cost,
                "slippage_cost": slip,
                "risk_budget": p.risk_budget,
                "planned_stop_loss": p.planned_loss,
                "expected_net_target_profit": p.quantity
                * (
                    p.signal.side * (p.target * (1 - p.signal.side * cfg.slippage) - p.entry)
                    - cfg.fee * (p.entry + p.target * (1 - p.signal.side * cfg.slippage))
                ),
                "exit_reason": reason,
                "equity_after": cash,
                "holding_minutes": (when - p.opened) / 60,
            }
        )
        position = None

    for i in range(first, last):
        time = contract.time[i]
        if time // 86400 != day:
            if day != -1:
                daily.append(
                    {
                        "date": iso(time - 1)[:10],
                        "equity": equity,
                        "pnl": equity - day_start,
                        "entries": entries,
                    }
                )
            day, day_start, entries, loss_streak = time // 86400, equity, 0, 0
        if position is not None and time in funding:
            cost = position.signal.side * position.quantity * mark.open[i] * funding[time]
            cash -= cost
            position.funding_cost += cost
            funding_total += cost
        if position is not None and time >= position.opened + 7200:
            gap_stop = position.signal.side * (mark.open[i] - position.stop) <= 0
            finish(contract.open[i], time, "STOP_GAP" if gap_stop else "TIME_LIMIT")

        if time in approved:
            signal = approved[time]
            if position is not None or last_close > signal.setup_start:
                counters["SETUP_WHILE_HOLDING"] += 1
            elif entries >= 2 or loss_streak >= 2:
                counters["DAILY_TRADE_LIMIT"] += 1
            elif context.direction(time) != signal.side:
                counters["DIRECTION_CHANGED_BEFORE_APPROVAL"] += 1
            else:
                a = bisect_left(contract.time, signal.time)
                # Only completed waiting minutes + current open; never current high/low.
                invalid = (
                    min([contract.open[i], *contract.low[a:i]]) < signal.sweep_extreme
                    if signal.side == 1
                    else max([contract.open[i], *contract.high[a:i]]) > signal.sweep_extreme
                )
                if invalid:
                    counters["INVALIDATED_WHILE_WAITING"] += 1
                else:
                    proposed, status = propose_retest(signal, contract.open[i], cash, cfg)
                    if proposed is not None and not (
                        signal.side * (mark.open[i] - proposed.stop) > 0
                        and signal.side * (proposed.target - mark.open[i]) > 0
                    ):
                        proposed, status = None, "MARK_OUTSIDE_PROTECTION"
                    counters[status] += 1
                    if proposed is not None:
                        position = proposed
                        cash -= position.entry_fee
                        fees += position.entry_fee
                        entries += 1
        if position is not None:
            holding_minutes += 1
            p = position
            worst_mark = mark.low[i] if p.signal.side == 1 else mark.high[i]
            unrealized = p.signal.side * p.quantity * (worst_mark - p.entry)
            worst_equity = cash + unrealized
            floor = min(floor, worst_equity)
            adverse_drawdown = max(adverse_drawdown, (peak - worst_equity) / peak)
            min_margin_ratio = min(
                min_margin_ratio,
                (p.margin - p.entry_fee - p.funding_cost + unrealized) / (p.quantity * worst_mark),
            )
            exit_event = protective_exit(p, contract, mark, i)
            if exit_event:
                raw, reason, ambiguous = exit_event
                both_touch += int(ambiguous)
                finish(raw, time + 60, reason)
        equity = cash
        if position is not None:
            equity += position.signal.side * position.quantity * (mark.close[i] - position.entry)
        floor = min(floor, equity)
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
    if position is not None:
        finish(contract.close[last - 1], end, "END_OF_SAMPLE")
        equity = cash
        floor = min(floor, equity)
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
    daily.append(
        {
            "date": iso(end - 1)[:10],
            "equity": equity,
            "pnl": equity - day_start,
            "entries": entries,
        }
    )
    values = [t["net_pnl"] for t in trades]
    wins, losses = sum(v for v in values if v > 0), -sum(v for v in values if v < 0)
    streak = max_streak = 0
    for value in values:
        streak = streak + 1 if value < 0 else 0
        max_streak = max(max_streak, streak)
    assert abs(equity - cfg.initial_equity - sum(values)) < 1e-7, "Ledger mismatch"
    assert abs(sum(d["pnl"] for d in daily) - sum(values)) < 1e-7, "Daily ledger mismatch"
    assert all(t["planned_stop_loss"] <= t["risk_budget"] + 1e-10 for t in trades)
    assert all(
        t["expected_net_target_profit"] + 1e-10 >= 2 * t["planned_stop_loss"] for t in trades
    )
    assert all(d["entries"] <= 2 for d in daily)
    assert all(t["holding_minutes"] <= 120 for t in trades)
    path = [cfg.initial_equity] + [d["equity"] for d in daily]
    rolling = [path[i] / path[i - 30] - 1 for i in range(30, len(path)) if path[i - 30] > 0]
    counters["APPROVAL_AFTER_SAMPLE"] += sum(t >= end for t in approved)
    summary = {
        "start": iso(start),
        "end_exclusive": iso(end),
        "signal_count": len(selected),
        "trades": len(trades),
        "final_equity": equity,
        "net_pnl": equity - cfg.initial_equity,
        "return_pct": (equity / cfg.initial_equity - 1) * 100,
        "win_rate_pct": sum(v > 0 for v in values) / len(values) * 100 if values else None,
        "profit_factor": wins / losses if losses else None,
        "max_drawdown_pct": drawdown * 100,
        "adverse_minute_drawdown_bound_pct": adverse_drawdown * 100,
        "adverse_minute_equity_floor": floor,
        "max_losing_streak": max_streak,
        "fees": fees,
        "funding_cost": funding_total,
        "slippage_cost_already_in_pnl": slippage_total,
        "best_trade": max(values) if values else None,
        "worst_trade": min(values) if values else None,
        "best_30d_return_pct": max(rolling) * 100 if rolling else None,
        "worst_30d_return_pct": min(rolling) * 100 if rolling else None,
        "both_touch_stop_first": both_touch,
        "minutes_exposed": holding_minutes,
        "min_isolated_margin_ratio_bound": min_margin_ratio if trades else None,
        "unsupported_margin_alert": min_margin_ratio <= 0.1,
        "entry_budget_overruns": sum(t["net_pnl"] < -t["risk_budget"] for t in trades),
        "exit_reasons": dict(Counter(t["exit_reason"] for t in trades)),
        "evidence": "PREVIOUSLY_SEEN_HISTORY_DIAGNOSTIC_ONLY",
    }
    configuration = {k: v for k, v in asdict(cfg).items() if k != "daily_loss_fraction"}
    configuration.update(max_trades_per_utc_day=2, max_holding_minutes=120, min_net_rr=2)
    return Result(configuration, summary, trades, daily, dict(counters))
