# free signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from app.domain.trading import (
    Decision,
    PerformanceSummary,
    ProposalStatus,
    StrategyDecision,
    TradeProposal,
)


def build_proposal(
    decision: StrategyDecision,
    performance: PerformanceSummary,
) -> TradeProposal:
    indicators = decision.indicators
    actionable = decision.decision in {Decision.LONG, Decision.SHORT}
    if indicators is None:
        trend_4h = trend_1h = "数据不足"
    else:
        trend_4h = (
            "多头排列"
            if indicators.close_4h > indicators.ema50_4h > indicators.ema200_4h
            else "空头排列"
            if indicators.close_4h < indicators.ema50_4h < indicators.ema200_4h
            else "趋势混合"
        )
        trend_1h = (
            "向上突破"
            if indicators.close_1h > indicators.donchian_high_20
            else "向下突破"
            if indicators.close_1h < indicators.donchian_low_20
            else "通道内部"
        )
    passed = [item.label for item in decision.checks if item.passed]
    failed = [item.label for item in decision.checks if not item.passed]
    if actionable:
        summary = f"固定策略给出{decision.decision.value}候选，等待用户确认。"
    elif decision.decision == Decision.BLOCKED:
        summary = "硬风控未通过，当前禁止开仓。"
    else:
        summary = "当前没有完整突破信号，继续等待已收盘1H K线。"
    if performance.closed_trades >= 50:
        probability = (
            f"历史样本胜率 {performance.win_rate_pct:.1f}%（{performance.closed_trades}笔）"
        )
        expected_r = f"历史净期望 {performance.expectancy_r:.2f}R/笔"
    else:
        probability = f"样本不足：仅 {performance.closed_trades}/50 笔，暂不显示可信胜率"
        expected_r = "样本不足，不能形成可靠预期"
    return TradeProposal(
        proposal_id=str(uuid4()),
        signal_id=decision.signal_id,
        status=ProposalStatus.PENDING if actionable else ProposalStatus.BLOCKED,
        created_at=decision.created_at,
        expires_at=decision.expires_at,
        decision=decision,
        summary=summary,
        trend_4h=trend_4h,
        trend_1h=trend_1h,
        supporting_reasons=tuple(passed[:6]),
        opposing_reasons=tuple(failed[:8]),
        probability_label=probability,
        expected_r=expected_r,
    )


def summarize_performance(
    trades: list[object], initial_equity: Decimal = Decimal("10000")
) -> PerformanceSummary:
    if not trades:
        return PerformanceSummary()
    net_values = [Decimal(str(item.net_pnl)) for item in trades]
    r_values = [Decimal(str(item.r_multiple)) for item in trades]
    wins = [value for value in net_values if value > 0]
    losses = [value for value in net_values if value < 0]
    profit_factor = None
    if losses:
        profit_factor = sum(wins, Decimal("0")) / abs(sum(losses, Decimal("0")))
    elif wins:
        profit_factor = Decimal("999")
    count = len(trades)
    equity = initial_equity
    high_water = initial_equity
    max_drawdown = Decimal("0")
    ordered_values = [
        Decimal(str(item.net_pnl)) for item in sorted(trades, key=lambda item: item.closed_at)
    ]
    for value in ordered_values:
        equity += value
        high_water = max(high_water, equity)
        drawdown = (equity - high_water) / high_water * Decimal("100")
        max_drawdown = min(max_drawdown, drawdown)
    return PerformanceSummary(
        closed_trades=count,
        wins=len(wins),
        losses=len(losses),
        win_rate_pct=Decimal(len(wins) * 100) / Decimal(count),
        profit_factor=profit_factor,
        expectancy_r=sum(r_values, Decimal("0")) / Decimal(count),
        net_pnl=sum(net_values, Decimal("0")),
        max_drawdown_pct=max_drawdown,
        sample_status="VALID_SAMPLE" if count >= 50 else "INSUFFICIENT_SAMPLE",
    )
