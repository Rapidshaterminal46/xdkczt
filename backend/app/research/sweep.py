"""Deterministic SOL sweep/reclaim hypothesis, isolated from runtime accounts."""

from __future__ import annotations

import math
from array import array
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal


@dataclass
class Bars:
    time: array = field(default_factory=lambda: array("q"))
    open: array = field(default_factory=lambda: array("d"))
    high: array = field(default_factory=lambda: array("d"))
    low: array = field(default_factory=lambda: array("d"))
    close: array = field(default_factory=lambda: array("d"))
    volume: array = field(default_factory=lambda: array("d"))

    def __len__(self) -> int:
        return len(self.time)

    def since(self, start: int) -> Bars:
        from bisect import bisect_left

        offset = bisect_left(self.time, start)
        return Bars(
            *(
                column[offset:]
                for column in (self.time, self.open, self.high, self.low, self.close, self.volume)
            )
        )

    def append(self, time: int, o: float, h: float, lo: float, c: float, v: float) -> None:
        if time % 60 or not all(math.isfinite(x) for x in (o, h, lo, c, v)):
            raise ValueError("Non-finite or misaligned bar")
        if min(o, lo, c) <= 0 or h < max(o, lo, c) or lo > min(o, h, c) or v < 0:
            raise ValueError("Invalid OHLCV")
        if self.time and time <= self.time[-1]:
            raise ValueError("Duplicate or unordered bar")
        for column, value in zip(
            (self.time, self.open, self.high, self.low, self.close, self.volume),
            (time, o, h, lo, c, v),
            strict=True,
        ):
            column.append(value)


def aggregate(bars: Bars, minutes: int) -> Bars:
    result = Bars()
    step = minutes * 60
    for i in range(0, len(bars), minutes):
        end = i + minutes
        if end > len(bars) or bars.time[i] % step:
            raise ValueError("Incomplete aggregate window")
        if any(bars.time[j] != bars.time[i] + (j - i) * 60 for j in range(i, end)):
            raise ValueError("Gap in aggregate window")
        result.append(
            bars.time[i],
            bars.open[i],
            max(bars.high[i:end]),
            min(bars.low[i:end]),
            bars.close[end - 1],
            sum(bars.volume[i:end]),
        )
    return result


def ema_series(values: array, period: int) -> list[float]:
    result = [math.nan] * len(values)
    if len(values) >= period:
        value = sum(values[:period]) / period
        result[period - 1] = value
        for i in range(period, len(values)):
            value += (values[i] - value) * (2 / (period + 1))
            result[i] = value
    return result


def atr_series(bars: Bars, period: int = 14) -> list[float]:
    result = [math.nan] * len(bars)
    ranges = [0.0] + [
        max(
            bars.high[i] - bars.low[i],
            abs(bars.high[i] - bars.close[i - 1]),
            abs(bars.low[i] - bars.close[i - 1]),
        )
        for i in range(1, len(bars))
    ]
    if len(bars) > period:
        value = sum(ranges[1 : period + 1]) / period
        result[period] = value
        for i in range(period + 1, len(bars)):
            value = (value * (period - 1) + ranges[i]) / period
            result[i] = value
    return result


@dataclass(frozen=True)
class Signal:
    time: int  # close boundary: all input candles are already complete
    side: int  # +1 long, -1 short
    close: float
    atr: float
    stop: float
    obstacle: float


def generate_signals(minute_bars: Bars) -> list[Signal]:
    bars = aggregate(minute_bars, 15)
    hourly = aggregate(minute_bars, 60)
    ema50, ema200 = ema_series(hourly.close, 50), ema_series(hourly.close, 200)
    atr = atr_series(bars)
    h = -1
    signals = []
    for i in range(20, len(bars)):
        time = bars.time[i] + 900
        while h + 1 < len(hourly) and hourly.time[h + 1] + 3600 <= time:
            h += 1
        if h < 199 or not math.isfinite(atr[i]) or atr[i] <= 0:
            continue
        low, high = min(bars.low[i - 20 : i]), max(bars.high[i - 20 : i])
        if bars.volume[i] <= 1.2 * sum(bars.volume[i - 20 : i]) / 20:
            continue
        if hourly.close[h] > ema50[h] > ema200[h] and bars.low[i] < low < bars.close[i]:
            signals.append(Signal(time, 1, bars.close[i], atr[i], bars.low[i] - 0.2 * atr[i], high))
        elif hourly.close[h] < ema50[h] < ema200[h] and bars.high[i] > high > bars.close[i]:
            signals.append(
                Signal(time, -1, bars.close[i], atr[i], bars.high[i] + 0.2 * atr[i], low)
            )
    return signals


@dataclass(frozen=True)
class Config:
    initial_equity: float = 30.0
    risk_fraction: float = 0.005
    daily_loss_fraction: float = 0.02
    leverage: float = 2.0
    fee: float = 0.0005
    slippage: float = 0.001
    delay_minutes: int = 5
    quantity_step: float = 0.1
    minimum_quantity: float = 0.1
    minimum_notional: float = 5.0
    price_tick: float = 0.001

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in asdict(self).values()):
            raise ValueError("Config must be finite")
        if not (
            self.initial_equity > 0
            and 0 < self.risk_fraction <= 0.02
            and 0 < self.daily_loss_fraction < 1
            and 1 <= self.leverage <= 2
        ):
            raise ValueError("Invalid risk configuration")
        if min(self.quantity_step, self.minimum_quantity, self.price_tick) <= 0:
            raise ValueError("Invalid exchange filter")
        if min(self.fee, self.slippage, self.minimum_notional, self.delay_minutes) < 0:
            raise ValueError("Negative cost/filter/delay")
        if not isinstance(self.delay_minutes, int):
            raise ValueError("Delay must be an integer number of minutes")


def rounded(value: float, step: float, *, up: bool = False) -> float:
    units = Decimal(str(value)) / Decimal(str(step))
    return float(
        units.to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR) * Decimal(str(step))
    )


@dataclass
class Position:
    signal: Signal
    opened: int
    entry: float
    stop: float
    target: float
    quantity: float
    entry_fee: float
    risk_budget: float
    planned_loss: float
    margin: float
    entry_slippage: float
    funding_cost: float = 0.0


def propose(
    signal: Signal, raw_entry: float, equity: float, cfg: Config
) -> tuple[Position | None, str]:
    if cfg.delay_minutes >= 15:
        return None, "EXPIRED"
    side = signal.side
    entry = raw_entry * (1 + side * cfg.slippage)
    if abs(entry - signal.close) > 0.25 * signal.atr:
        return None, "PRICE_MOVED"
    stop = rounded(signal.stop, cfg.price_tick, up=side == -1)
    distance = side * (entry - stop)
    if stop <= 0 or distance <= 0:
        return None, "INVALID_STOP"
    target = rounded(entry + side * 2 * distance, cfg.price_tick, up=side == 1)
    if target <= 0 or side * (signal.obstacle - target) < 0:
        return None, "TARGET_OBSTRUCTED"
    stop_fill = stop * (1 - side * cfg.slippage)
    unit_loss = side * (entry - stop_fill) + cfg.fee * (entry + stop_fill)
    risk_budget = equity * cfg.risk_fraction
    if equity <= 0:
        return None, "NO_EQUITY"
    raw_quantity = min(risk_budget / unit_loss, equity / (entry / cfg.leverage + entry * cfg.fee))
    quantity = rounded(raw_quantity, cfg.quantity_step)
    if quantity < cfg.minimum_quantity or quantity * entry < cfg.minimum_notional:
        return None, "BELOW_EXCHANGE_MINIMUM"
    return Position(
        signal=signal,
        opened=signal.time + cfg.delay_minutes * 60,
        entry=entry,
        stop=stop,
        target=target,
        quantity=quantity,
        entry_fee=entry * quantity * cfg.fee,
        risk_budget=risk_budget,
        planned_loss=unit_loss * quantity,
        margin=entry * quantity / cfg.leverage,
        entry_slippage=abs(entry - raw_entry) * quantity,
    ), "ENTERED"


def protective_exit(
    position: Position, contract: Bars, mark: Bars, i: int
) -> tuple[float, str, bool] | None:
    side, stop, target = position.signal.side, position.stop, position.target
    stop_hit = mark.low[i] <= stop if side == 1 else mark.high[i] >= stop
    target_hit = mark.high[i] >= target if side == 1 else mark.low[i] <= target
    if not stop_hit and not target_hit:
        return None
    # Unknown intraminute order: always use the losing event if both are touched.
    level = stop if stop_hit else target
    gap = side * (mark.open[i] - stop) <= 0 if stop_hit else side * (mark.open[i] - target) >= 0
    basis = contract.open[i] - mark.open[i]
    raw = level + basis
    if gap:
        raw = min(raw, contract.open[i]) if side == 1 else max(raw, contract.open[i])
    return raw, "STOP" if stop_hit else "TARGET", stop_hit and target_hit


def iso(time: int) -> str:
    return datetime.fromtimestamp(time, UTC).isoformat()


@dataclass
class Result:
    config: dict
    summary: dict
    trades: list[dict]
    daily: list[dict]
    rejections: dict


def simulate(
    contract: Bars,
    mark: Bars,
    funding: dict[int, float],
    signals: list[Signal],
    start: int,
    end: int,
    cfg: Config,
) -> Result:
    from bisect import bisect_left

    if len(contract) != len(mark) or contract.time != mark.time:
        raise ValueError("Contract/mark timelines differ")
    if any(b - a != 60 for a, b in zip(contract.time, contract.time[1:], strict=False)):
        raise ValueError("Missing minutes")
    first, last = bisect_left(contract.time, start), bisect_left(contract.time, end)
    if first >= last or contract.time[first] != start or contract.time[last - 1] != end - 60:
        raise ValueError("Requested interval is not fully covered")
    approved = {s.time + cfg.delay_minutes * 60: s for s in signals if start <= s.time < end}
    observed = {s.time: s for s in signals if start <= s.time < end}
    ignored: set[int] = set()
    counters: Counter = Counter()
    trades: list[dict] = []
    daily: list[dict] = []
    cash = equity = high_water = floor = cfg.initial_equity
    max_drawdown = fees = funding_total = slippage_total = 0.0
    adverse_drawdown = 0.0
    min_margin_ratio = 1.0
    position: Position | None = None
    day = -1
    day_start = equity
    day_halted = False
    daily_halts = 0
    holding_minutes = 0
    both_touch = 0

    def finish(raw: float, when: int, reason: str) -> None:
        nonlocal cash, position, fees, slippage_total
        assert position is not None
        p = position
        fill = raw * (1 - p.signal.side * cfg.slippage)
        exit_fee = fill * p.quantity * cfg.fee
        gross = p.signal.side * (fill - p.entry) * p.quantity
        cash += gross - exit_fee
        fees += exit_fee
        slippage = p.entry_slippage + abs(fill - raw) * p.quantity
        slippage_total += slippage
        net = gross - p.entry_fee - exit_fee - p.funding_cost
        trades.append(
            {
                "signal_time": iso(p.signal.time),
                "opened_at": iso(p.opened),
                "closed_at": iso(when),
                "side": "LONG" if p.signal.side == 1 else "SHORT",
                "entry": p.entry,
                "exit": fill,
                "stop": p.stop,
                "target": p.target,
                "quantity": p.quantity,
                "net_pnl": net,
                "gross_pnl": gross,
                "fees": p.entry_fee + exit_fee,
                "funding_cost": p.funding_cost,
                "slippage_cost": slippage,
                "risk_budget": p.risk_budget,
                "planned_stop_loss": p.planned_loss,
                "exit_reason": reason,
                "equity_after": cash,
                "holding_minutes": max(1, (when - p.opened) / 60),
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
                        "halted": day_halted,
                    }
                )
            day, day_start, day_halted = time // 86400, equity, False
        # Settlement comes before same-time exits/entries, using only the preexisting position.
        if position is not None and time in funding:
            cost = position.signal.side * position.quantity * mark.open[i] * funding[time]
            cash -= cost
            position.funding_cost += cost
            funding_total += cost
        opening_equity = cash
        if position is not None:
            opening_equity += (
                position.signal.side * position.quantity * (mark.open[i] - position.entry)
            )
        if opening_equity <= day_start * (1 - cfg.daily_loss_fraction) and not day_halted:
            day_halted = True
            daily_halts += 1
        # A signal produced while already holding is not queued for a later entry.
        if time in observed and position is not None:
            ignored.add(time)
        if time in approved:
            signal = approved[time]
            if signal.time in ignored or position is not None:
                counters["ALREADY_HOLDING"] += 1
            elif day_halted:
                counters["DAILY_HALT"] += 1
            else:
                position, status = propose(signal, contract.open[i], cash, cfg)
                counters[status] += 1
                if position is not None:
                    cash -= position.entry_fee
                    fees += position.entry_fee
        if position is not None:
            holding_minutes += 1
            p = position
            worst_mark = mark.low[i] if p.signal.side == 1 else mark.high[i]
            worst_unrealized = p.signal.side * p.quantity * (worst_mark - p.entry)
            worst_equity = cash + worst_unrealized
            floor = min(floor, worst_equity)
            adverse_drawdown = max(adverse_drawdown, (high_water - worst_equity) / high_water)
            # Deliberately includes the full exit minute; conservative diagnostic, not a fill path.
            margin_ratio = (p.margin - p.entry_fee - p.funding_cost + worst_unrealized) / (
                p.quantity * worst_mark
            )
            min_margin_ratio = min(min_margin_ratio, margin_ratio)
            exit_event = protective_exit(p, contract, mark, i)
            if exit_event:
                raw, reason, ambiguous = exit_event
                both_touch += int(ambiguous)
                finish(raw, time + 60, reason)
        equity = cash
        if position is not None:
            equity += position.signal.side * position.quantity * (mark.close[i] - position.entry)
        floor = min(floor, equity)
        high_water = max(high_water, equity)
        max_drawdown = max(max_drawdown, (high_water - equity) / high_water)
        if equity <= day_start * (1 - cfg.daily_loss_fraction) and not day_halted:
            day_halted = True
            daily_halts += 1
    if position is not None:
        finish(contract.close[last - 1], end, "END_OF_SAMPLE")
        equity = cash
        floor = min(floor, equity)
        high_water = max(high_water, equity)
        max_drawdown = max(max_drawdown, (high_water - equity) / high_water)
    daily.append(
        {
            "date": iso(end - 1)[:10],
            "equity": equity,
            "pnl": equity - day_start,
            "halted": day_halted,
        }
    )
    values = [t["net_pnl"] for t in trades]
    wins, losses = sum(v for v in values if v > 0), -sum(v for v in values if v < 0)
    streak = max_streak = 0
    for value in values:
        streak = streak + 1 if value < 0 else 0
        max_streak = max(max_streak, streak)
    if abs(equity - cfg.initial_equity - sum(values)) > 1e-7:
        raise AssertionError("Ledger does not reconcile")
    if any(t["planned_stop_loss"] > t["risk_budget"] + 1e-10 for t in trades):
        raise AssertionError("Risk budget exceeded at entry")
    # Fixed 30-day windows, so a lucky calendar boundary cannot masquerade as 100x/month.
    path = [cfg.initial_equity] + [d["equity"] for d in daily]
    rolling = [path[i] / path[i - 30] - 1 for i in range(30, len(path)) if path[i - 30] > 0]
    summary = {
        "start": iso(start),
        "end_exclusive": iso(end),
        "signal_count": len(observed),
        "trades": len(trades),
        "final_equity": equity,
        "net_pnl": equity - cfg.initial_equity,
        "return_pct": (equity / cfg.initial_equity - 1) * 100,
        "win_rate_pct": sum(v > 0 for v in values) / len(values) * 100 if values else None,
        "profit_factor": wins / losses if losses else None,
        "max_drawdown_pct": max_drawdown * 100,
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
        "daily_halts": daily_halts,
        "both_touch_stop_first": both_touch,
        "minutes_exposed": holding_minutes,
        "min_isolated_margin_ratio_bound": min_margin_ratio if trades else None,
        "unsupported_margin_alert": min_margin_ratio <= 0.1,
        "entry_budget_overruns": sum(t["net_pnl"] < -t["risk_budget"] for t in trades),
    }
    return Result(asdict(cfg), summary, trades, daily, dict(counters))
