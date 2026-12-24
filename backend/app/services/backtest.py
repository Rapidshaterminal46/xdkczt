# free signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from app.domain.models import KlineReadiness, MarketDataState, MarketOverview, MarketPriceSnapshot
from app.domain.trading import (
    BacktestReport,
    BacktestRequest,
    Decision,
    PaperAccount,
    PaperTrade,
    Side,
)
from app.services.analysis import summarize_performance
from app.services.indicators import IndicatorError, calculate_indicators, wilder_atr
from app.services.strategy import STRATEGY_VERSION, evaluate_strategy


def run_bar_backtest(
    *,
    klines_1h: list,
    klines_4h: list,
    request: BacktestRequest,
    source: str,
    evaluation_eligible: bool,
) -> BacktestReport:
    started = datetime.now(UTC)
    trades: list[PaperTrade] = []
    equity = request.account_equity
    index = 100
    while index < len(klines_1h) - 1:
        sample_1h = klines_1h[: index + 1]
        signal_bar = sample_1h[-1]
        sample_4h = [item for item in klines_4h if item.close_time <= signal_bar.close_time]
        if len(sample_4h) < 200:
            index += 1
            continue
        try:
            indicators = calculate_indicators(sample_1h, sample_4h)
        except IndicatorError:
            index += 1
            continue
        spread = Decimal("0.03")
        snapshot = MarketPriceSnapshot(
            source=source,
            symbol="SOLUSDT",
            observed_at=signal_bar.close_time,
            source_time=signal_bar.close_time,
            last_price=signal_bar.close,
            mark_price=signal_bar.close,
            index_price=signal_bar.close,
            funding_rate=Decimal("0"),
            next_funding_at=signal_bar.close_time + timedelta(hours=8),
            bid_price=signal_bar.close * (Decimal("1") - spread / Decimal("200")),
            ask_price=signal_bar.close * (Decimal("1") + spread / Decimal("200")),
            spread_pct=spread,
        )
        account = PaperAccount(
            account_id="SYSTEM_SHADOW",
            initial_equity=request.account_equity,
            cash_balance=equity,
            equity=equity,
            high_water_mark=max(equity, request.account_equity),
            daily_start_equity=equity,
            updated_at=signal_bar.close_time,
        )
        market = MarketOverview(
            symbol="SOLUSDT",
            state=MarketDataState.READY,
            signals_allowed=True,
            source_label=source,
            data_mode=source,
            evaluation_eligible=evaluation_eligible,
            refreshed_at=signal_bar.close_time,
            price=snapshot,
            klines=(
                KlineReadiness(
                    interval="1h",
                    stored_closed_count=len(sample_1h),
                    required_count=100,
                    warmed_up=True,
                ),
            ),
        )
        decision = evaluate_strategy(
            market=market, indicators=indicators, account=account, macro_clear=True
        )
        if decision.decision not in {Decision.LONG, Decision.SHORT} or decision.stop_price is None:
            index += 1
            continue
        next_bar = klines_1h[index + 1]
        entry = next_bar.open * (
            Decimal("1") + request.slippage_rate
            if decision.side == Side.LONG
            else Decimal("1") - request.slippage_rate
        )
        stop = decision.stop_price
        risk_distance = abs(entry - stop)
        if (
            risk_distance < Decimal("2") * indicators.atr14_1h
            or risk_distance > Decimal("3") * indicators.atr14_1h
            or decision.quantity is None
        ):
            index += 1
            continue
        quantity = decision.quantity
        remaining = quantity
        realized = -(entry * quantity * request.fee_rate)
        reached_1r = False
        reduced_at_2r = False
        highest_close = entry
        lowest_close = entry
        exit_price = next_bar.close
        exit_reason = "TIME_EXIT_7D"
        exit_index = min(index + 168, len(klines_1h) - 1)
        target_2r = (
            entry + Decimal("2") * risk_distance
            if decision.side == Side.LONG
            else entry - Decimal("2") * risk_distance
        )
        for candidate_index in range(index + 1, exit_index + 1):
            bar = klines_1h[candidate_index]
            stop_hit = bar.low <= stop if decision.side == Side.LONG else bar.high >= stop
            target_2r_hit = (
                bar.high >= target_2r if decision.side == Side.LONG else bar.low <= target_2r
            )
            if stop_hit:
                exit_price = stop * (
                    Decimal("1") - request.slippage_rate
                    if decision.side == Side.LONG
                    else Decimal("1") + request.slippage_rate
                )
                exit_reason = "STOP_MARKET"
                exit_index = candidate_index
                realized += _leg_net(
                    side=decision.side,
                    entry=entry,
                    exit_price=exit_price,
                    quantity=remaining,
                    fee_rate=request.fee_rate,
                )
                remaining = Decimal("0")
                break
            if target_2r_hit and not reduced_at_2r:
                partial_quantity = quantity * Decimal("0.5")
                realized += _leg_net(
                    side=decision.side,
                    entry=entry,
                    exit_price=target_2r,
                    quantity=partial_quantity,
                    fee_rate=request.fee_rate,
                )
                remaining -= partial_quantity
                reduced_at_2r = True
            close_progress = bar.close - entry if decision.side == Side.LONG else entry - bar.close
            if close_progress >= risk_distance:
                reached_1r = True
            if reached_1r:
                fee_buffer = entry * request.fee_rate * Decimal("2")
                break_even = (
                    entry + fee_buffer if decision.side == Side.LONG else entry - fee_buffer
                )
                stop = (
                    max(stop, break_even) if decision.side == Side.LONG else min(stop, break_even)
                )
            highest_close = max(highest_close, bar.close)
            lowest_close = min(lowest_close, bar.close)
            if reduced_at_2r:
                latest_atr = wilder_atr(klines_1h[: candidate_index + 1], 14)
                chandelier = (
                    highest_close - Decimal("2.5") * latest_atr
                    if decision.side == Side.LONG
                    else lowest_close + Decimal("2.5") * latest_atr
                )
                stop = (
                    max(stop, chandelier) if decision.side == Side.LONG else min(stop, chandelier)
                )
            held_hours = candidate_index - index
            if held_hours >= 48 and close_progress < Decimal("0.5") * risk_distance:
                exit_price = _market_exit(bar.close, decision.side, request.slippage_rate)
                exit_reason = "TIME_EXIT_48H"
                exit_index = candidate_index
                realized += _leg_net(
                    side=decision.side,
                    entry=entry,
                    exit_price=exit_price,
                    quantity=remaining,
                    fee_rate=request.fee_rate,
                )
                remaining = Decimal("0")
                break
        if remaining > 0:
            exit_price = klines_1h[exit_index].close
            exit_price = _market_exit(exit_price, decision.side, request.slippage_rate)
            realized += _leg_net(
                side=decision.side,
                entry=entry,
                exit_price=exit_price,
                quantity=remaining,
                fee_rate=request.fee_rate,
            )
        net = realized
        risk_value = risk_distance * quantity
        trades.append(
            PaperTrade(
                trade_id=str(uuid4()),
                account_id="SYSTEM_SHADOW",
                side=decision.side,
                quantity=quantity,
                entry_price=entry,
                exit_price=exit_price,
                opened_at=next_bar.open_time,
                closed_at=klines_1h[exit_index].close_time,
                net_pnl=net,
                r_multiple=net / risk_value,
                exit_reason=exit_reason,
            )
        )
        equity += net
        index = exit_index + 2
    performance = summarize_performance(trades, request.account_equity)
    limitations = (
        *(
            (
                f"SAMPLE_INSUFFICIENT: 当前仅 {performance.closed_trades}/50 笔，"
                "胜率和期望只用于流程验证",
            )
            if performance.closed_trades < 50
            else ()
        ),
        "BAR_LEVEL_RESEARCH: 当前数据没有1分钟标记价格，采用1H最保守同柱顺序",
        "未纳入真实盘口深度、逐次资金费率和用户确认延迟分布",
        "该报告不能授权Testnet或实盘",
    )
    eligible = (
        evaluation_eligible
        and performance.closed_trades >= 50
        and performance.expectancy_r > 0
        and performance.profit_factor is not None
        and performance.profit_factor >= Decimal("1.15")
    )
    return BacktestReport(
        run_id=str(uuid4()),
        source=source,
        strategy_version=STRATEGY_VERSION,
        started_at=started,
        finished_at=datetime.now(UTC),
        bar_count=len(klines_1h),
        performance=performance,
        eligible_for_promotion=eligible,
        limitations=limitations,
    )


def _market_exit(price: Decimal, side: Side, slippage: Decimal) -> Decimal:
    return price * (Decimal("1") - slippage if side == Side.LONG else Decimal("1") + slippage)


def _leg_net(
    *,
    side: Side,
    entry: Decimal,
    exit_price: Decimal,
    quantity: Decimal,
    fee_rate: Decimal,
) -> Decimal:
    direction = Decimal("1") if side == Side.LONG else Decimal("-1")
    gross = (exit_price - entry) * quantity * direction
    exit_fee = exit_price * quantity * fee_rate
    return gross - exit_fee
