from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from app.domain.models import MarketOverview
from app.domain.trading import (
    Decision,
    IndicatorSnapshot,
    PaperAccount,
    RuleCheck,
    Side,
    StrategyDecision,
)

STRATEGY_VERSION = "SOL_TREND_BREAKOUT_V1"


def _check(code: str, label: str, passed: bool, actual: object, required: str) -> RuleCheck:
    return RuleCheck(
        code=code,
        label=label,
        passed=passed,
        actual=str(actual),
        required=required,
    )


def _position_size(
    *, account: PaperAccount, entry: Decimal, stop: Decimal
) -> tuple[Decimal, Decimal, Decimal]:
    risk_rate = Decimal("0.001") if account.drawdown_pct <= Decimal("-4") else Decimal("0.0025")
    risk_amount = account.equity * risk_rate
    stop_pct = abs(entry - stop) / entry
    effective_loss_pct = stop_pct + Decimal("0.0005") * 2 + Decimal("0.001")
    risk_notional = risk_amount / effective_loss_pct
    notional = min(risk_notional, account.equity * Decimal("0.20"))
    quantity = (notional / entry).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return quantity, quantity * entry, risk_amount


def evaluate_strategy(
    *,
    market: MarketOverview,
    indicators: IndicatorSnapshot,
    account: PaperAccount,
    macro_clear: bool,
) -> StrategyDecision:
    now = datetime.now(UTC)
    snapshot = market.price
    if snapshot is None:
        return StrategyDecision(
            signal_id=f"{STRATEGY_VERSION}:SOLUSDT:NONE:{indicators.signal_close_time.isoformat()}",
            source=market.data_mode,
            decision=Decision.BLOCKED,
            created_at=now,
            expires_at=indicators.signal_close_time + timedelta(hours=1),
            evaluation_eligible=False,
            indicators=indicators,
            blockers=("MARKET_SNAPSHOT_MISSING",),
        )

    long_stop = min(
        snapshot.ask_price - Decimal("2") * indicators.atr14_1h,
        indicators.recent_swing_low - Decimal("0.2") * indicators.atr14_1h,
    )
    short_stop = max(
        snapshot.bid_price + Decimal("2") * indicators.atr14_1h,
        indicators.recent_swing_high + Decimal("0.2") * indicators.atr14_1h,
    )
    long_distance = snapshot.ask_price - long_stop
    short_distance = short_stop - snapshot.bid_price
    common = [
        _check("MARKET_READY", "行情质量", market.signals_allowed, market.state, "READY"),
        _check(
            "SPREAD",
            "盘口价差",
            snapshot.spread_pct <= Decimal("0.05"),
            f"{snapshot.spread_pct}%",
            "≤ 0.05%",
        ),
        _check(
            "FUTURES_INDEX_DEVIATION",
            "合约与指数偏离",
            abs(snapshot.mark_price - snapshot.index_price) / snapshot.index_price
            <= Decimal("0.003"),
            f"{abs(snapshot.mark_price - snapshot.index_price) / snapshot.index_price * 100}%",
            "≤ 0.30%",
        ),
        _check(
            "MACRO_WINDOW",
            "重大宏观事件窗口",
            macro_clear,
            "窗口安全" if macro_clear else "命中禁开窗口",
            "无禁止事件",
        ),
        _check(
            "ACCOUNT_RISK",
            "账户允许新开仓",
            account.new_entries_allowed,
            account.halt_reason or "正常",
            "允许",
        ),
    ]
    long_checks = [
        _check(
            "LONG_4H_CLOSE_EMA50",
            "4H收盘高于EMA50",
            indicators.close_4h > indicators.ema50_4h,
            indicators.close_4h,
            f"> {indicators.ema50_4h}",
        ),
        _check(
            "LONG_EMA_ALIGNMENT",
            "EMA50高于EMA200",
            indicators.ema50_4h > indicators.ema200_4h,
            indicators.ema50_4h,
            f"> {indicators.ema200_4h}",
        ),
        _check(
            "LONG_BREAKOUT",
            "1H向上突破唐奇安通道",
            indicators.close_1h > indicators.donchian_high_20,
            indicators.close_1h,
            f"> {indicators.donchian_high_20}",
        ),
        _check(
            "LONG_VOLUME",
            "突破成交量确认",
            indicators.volume_ratio > Decimal("1.2"),
            indicators.volume_ratio,
            "> 1.20",
        ),
        _check(
            "LONG_CHASE",
            "突破后未过度追价",
            indicators.close_1h - indicators.donchian_high_20
            <= Decimal("0.5") * indicators.atr14_1h,
            indicators.close_1h - indicators.donchian_high_20,
            f"≤ {Decimal('0.5') * indicators.atr14_1h}",
        ),
        _check(
            "LONG_STOP_DISTANCE",
            "止损距离",
            Decimal("2") * indicators.atr14_1h
            <= long_distance
            <= Decimal("3") * indicators.atr14_1h,
            long_distance,
            "2–3 ATR",
        ),
        _check(
            "LONG_FUNDING",
            "多单资金费率",
            snapshot.funding_rate <= Decimal("0.0003"),
            f"{snapshot.funding_rate * 100}%/8h",
            "≤ 0.03%/8h",
        ),
    ]
    short_checks = [
        _check(
            "SHORT_4H_CLOSE_EMA50",
            "4H收盘低于EMA50",
            indicators.close_4h < indicators.ema50_4h,
            indicators.close_4h,
            f"< {indicators.ema50_4h}",
        ),
        _check(
            "SHORT_EMA_ALIGNMENT",
            "EMA50低于EMA200",
            indicators.ema50_4h < indicators.ema200_4h,
            indicators.ema50_4h,
            f"< {indicators.ema200_4h}",
        ),
        _check(
            "SHORT_BREAKOUT",
            "1H向下突破唐奇安通道",
            indicators.close_1h < indicators.donchian_low_20,
            indicators.close_1h,
            f"< {indicators.donchian_low_20}",
        ),
        _check(
            "SHORT_VOLUME",
            "突破成交量确认",
            indicators.volume_ratio > Decimal("1.2"),
            indicators.volume_ratio,
            "> 1.20",
        ),
        _check(
            "SHORT_CHASE",
            "跌破后未过度追价",
            indicators.donchian_low_20 - indicators.close_1h
            <= Decimal("0.5") * indicators.atr14_1h,
            indicators.donchian_low_20 - indicators.close_1h,
            f"≤ {Decimal('0.5') * indicators.atr14_1h}",
        ),
        _check(
            "SHORT_STOP_DISTANCE",
            "止损距离",
            Decimal("2") * indicators.atr14_1h
            <= short_distance
            <= Decimal("3") * indicators.atr14_1h,
            short_distance,
            "2–3 ATR",
        ),
        _check(
            "SHORT_FUNDING",
            "空单资金费率",
            snapshot.funding_rate >= Decimal("-0.0003"),
            f"{snapshot.funding_rate * 100}%/8h",
            "≥ -0.03%/8h",
        ),
    ]
    common_passed = all(item.passed for item in common)
    long_passed = common_passed and all(item.passed for item in long_checks)
    short_passed = common_passed and all(item.passed for item in short_checks)
    side = Side.LONG if long_passed else Side.SHORT if short_passed else None
    directional = (
        long_checks
        if side == Side.LONG
        else short_checks
        if side == Side.SHORT
        else (*long_checks, *short_checks)
    )
    blockers = tuple(item.code for item in (*common, *directional) if not item.passed)
    if not common_passed:
        decision = Decision.BLOCKED
    elif side is None:
        decision = Decision.WAIT
    else:
        decision = Decision(side.value)
    entry = snapshot.ask_price if side == Side.LONG else snapshot.bid_price if side else None
    stop = long_stop if side == Side.LONG else short_stop if side else None
    quantity = notional = risk_amount = initial_r = None
    if entry is not None and stop is not None:
        quantity, notional, risk_amount = _position_size(account=account, entry=entry, stop=stop)
        initial_r = abs(entry - stop)
    direction_code = side.value if side else "NONE"
    return StrategyDecision(
        signal_id=f"{STRATEGY_VERSION}:SOLUSDT:{direction_code}:{indicators.signal_close_time.isoformat()}",
        source=snapshot.source,
        decision=decision,
        side=side,
        created_at=now,
        expires_at=indicators.signal_close_time + timedelta(hours=1),
        estimated_entry=entry,
        breakout_level=(
            indicators.donchian_high_20
            if side == Side.LONG
            else indicators.donchian_low_20
            if side
            else None
        ),
        stop_price=stop,
        initial_r=initial_r,
        quantity=quantity,
        notional=notional,
        risk_amount=risk_amount,
        evaluation_eligible=market.evaluation_eligible,
        indicators=indicators,
        checks=tuple((*common, *directional)),
        blockers=blockers,
    )
