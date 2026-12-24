# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Side(StrEnum):
    LONG = "LONG"
    SHORT = "SHORT"


class Decision(StrEnum):
    LONG = "LONG"
    SHORT = "SHORT"
    WAIT = "WAIT"
    BLOCKED = "BLOCKED"


class AiDecisionState(StrEnum):
    UNAVAILABLE = "UNAVAILABLE"
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    STOPPED = "STOPPED"


class ProposalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    BLOCKED = "BLOCKED"


class PositionStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class AccountId(StrEnum):
    SYSTEM_SHADOW = "SYSTEM_SHADOW"
    USER_PAPER = "USER_PAPER"
    MANUAL_PAPER = "MANUAL_PAPER"


class ManualOrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_MARKET = "STOP_MARKET"


class ManualOrderStatus(StrEnum):
    OPEN = "OPEN"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class ManualPositionStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class RuleCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    label: str
    passed: bool
    actual: str
    required: str
    hard_gate: bool = True


class IndicatorSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    calculated_at: datetime
    signal_close_time: datetime
    close_1h: Decimal
    close_4h: Decimal
    ema50_4h: Decimal
    ema200_4h: Decimal
    donchian_high_20: Decimal
    donchian_low_20: Decimal
    atr14_1h: Decimal
    volume_sma_20: Decimal
    volume_ratio: Decimal
    recent_swing_low: Decimal
    recent_swing_high: Decimal
    macd: Decimal
    macd_signal: Decimal
    bollinger_upper: Decimal
    bollinger_middle: Decimal
    bollinger_lower: Decimal


class StrategyDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    strategy_version: str = "SOL_TREND_BREAKOUT_V1"
    signal_id: str
    source: str
    symbol: str = "SOLUSDT"
    decision: Decision
    side: Side | None = None
    created_at: datetime
    expires_at: datetime
    estimated_entry: Decimal | None = None
    breakout_level: Decimal | None = None
    stop_price: Decimal | None = None
    initial_r: Decimal | None = None
    quantity: Decimal | None = None
    notional: Decimal | None = None
    risk_amount: Decimal | None = None
    evaluation_eligible: bool = False
    indicators: IndicatorSnapshot | None = None
    checks: tuple[RuleCheck, ...] = ()
    blockers: tuple[str, ...] = ()


class TradeProposal(BaseModel):
    model_config = ConfigDict(frozen=True)

    proposal_id: str
    signal_id: str
    status: ProposalStatus
    created_at: datetime
    expires_at: datetime
    decision: StrategyDecision
    summary: str
    trend_4h: str
    trend_1h: str
    supporting_reasons: tuple[str, ...]
    opposing_reasons: tuple[str, ...]
    probability_label: str
    expected_r: str
    evidence_mode: str = "DETERMINISTIC_ANALYSIS"
    approved_at: datetime | None = None


class PaperAccount(BaseModel):
    model_config = ConfigDict(frozen=True)

    account_id: AccountId
    initial_equity: Decimal = Decimal("10000")
    cash_balance: Decimal = Decimal("10000")
    equity: Decimal = Decimal("10000")
    high_water_mark: Decimal = Decimal("10000")
    daily_start_equity: Decimal = Decimal("10000")
    realized_pnl: Decimal = Decimal("0")
    unrealized_pnl: Decimal = Decimal("0")
    total_fees: Decimal = Decimal("0")
    total_funding: Decimal = Decimal("0")
    drawdown_pct: Decimal = Decimal("0")
    daily_pnl_pct: Decimal = Decimal("0")
    daily_anchor_date: str = ""
    new_entries_allowed: bool = True
    halt_reason: str | None = None
    updated_at: datetime


class PaperPosition(BaseModel):
    model_config = ConfigDict(frozen=True)

    position_id: str
    account_id: AccountId
    source: str
    signal_id: str
    side: Side
    status: PositionStatus = PositionStatus.OPEN
    quantity: Decimal = Field(gt=0)
    remaining_quantity: Decimal = Field(gt=0)
    entry_price: Decimal = Field(gt=0)
    initial_stop: Decimal = Field(gt=0)
    current_stop: Decimal = Field(gt=0)
    initial_r: Decimal = Field(gt=0)
    highest_close: Decimal = Field(gt=0)
    lowest_close: Decimal = Field(gt=0)
    opened_at: datetime
    updated_at: datetime
    reached_1r: bool = False
    reduced_at_2r: bool = False
    fees_paid: Decimal = Decimal("0")
    funding_paid: Decimal = Decimal("0")
    realized_partial_pnl: Decimal = Decimal("0")
    next_funding_at: datetime | None = None


class PaperTrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    trade_id: str
    account_id: AccountId
    side: Side
    quantity: Decimal
    entry_price: Decimal
    exit_price: Decimal
    opened_at: datetime
    closed_at: datetime
    net_pnl: Decimal
    r_multiple: Decimal
    exit_reason: str


class ManualPaperOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    order_id: str
    account_id: AccountId = AccountId.MANUAL_PAPER
    source: str
    symbol: str = "SOLUSDT"
    side: Side
    order_type: ManualOrderType
    status: ManualOrderStatus
    quantity: Decimal = Field(gt=0)
    leverage: int = Field(ge=1, le=3)
    price: Decimal | None = Field(default=None, gt=0)
    trigger_price: Decimal | None = Field(default=None, gt=0)
    take_profit: Decimal | None = Field(default=None, gt=0)
    stop_loss: Decimal | None = Field(default=None, gt=0)
    average_fill_price: Decimal | None = Field(default=None, gt=0)
    filled_quantity: Decimal = Field(default=Decimal("0"), ge=0)
    fee_paid: Decimal = Field(default=Decimal("0"), ge=0)
    reject_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    filled_at: datetime | None = None


class ManualPaperPosition(BaseModel):
    model_config = ConfigDict(frozen=True)

    position_id: str
    account_id: AccountId = AccountId.MANUAL_PAPER
    source: str
    symbol: str = "SOLUSDT"
    side: Side
    status: ManualPositionStatus = ManualPositionStatus.OPEN
    quantity: Decimal = Field(gt=0)
    entry_price: Decimal = Field(gt=0)
    leverage: int = Field(ge=1, le=3)
    isolated_margin: Decimal = Field(gt=0)
    liquidation_price: Decimal = Field(ge=0)
    take_profit: Decimal | None = Field(default=None, gt=0)
    stop_loss: Decimal | None = Field(default=None, gt=0)
    unrealized_pnl: Decimal = Decimal("0")
    realized_pnl: Decimal = Decimal("0")
    fees_paid: Decimal = Field(default=Decimal("0"), ge=0)
    opened_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    close_price: Decimal | None = Field(default=None, gt=0)
    close_reason: str | None = None


class ManualOrderRequest(BaseModel):
    side: Side
    order_type: ManualOrderType
    quantity: Decimal = Field(gt=0)
    leverage: int = Field(default=2, ge=1, le=3)
    price: Decimal | None = Field(default=None, gt=0)
    trigger_price: Decimal | None = Field(default=None, gt=0)
    take_profit: Decimal | None = Field(default=None, gt=0)
    stop_loss: Decimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_order_price(self) -> ManualOrderRequest:
        if self.order_type is ManualOrderType.LIMIT and self.price is None:
            raise ValueError("LIMIT orders require price")
        if self.order_type is ManualOrderType.STOP_MARKET and self.trigger_price is None:
            raise ValueError("STOP_MARKET orders require trigger_price")
        return self


class ManualCapitalRequest(BaseModel):
    equity: Decimal = Field(ge=Decimal("100"), le=Decimal("100000000"))


class ManualOrderPriceUpdate(BaseModel):
    price: Decimal = Field(gt=0)


class ManualProtectionUpdate(BaseModel):
    take_profit: Decimal | None = Field(default=None, gt=0)
    stop_loss: Decimal | None = Field(default=None, gt=0)


class ManualTerminalSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    generated_at: datetime
    account: PaperAccount
    available_balance: Decimal
    used_margin: Decimal
    source: str
    mark_price: Decimal | None = None
    position: ManualPaperPosition | None = None
    open_orders: tuple[ManualPaperOrder, ...] = ()
    recent_orders: tuple[ManualPaperOrder, ...] = ()
    notice: str = "PAPER ONLY · EXECUTION DISABLED"


class PerformanceSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    closed_trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate_pct: Decimal = Decimal("0")
    profit_factor: Decimal | None = None
    expectancy_r: Decimal = Decimal("0")
    net_pnl: Decimal = Decimal("0")
    max_drawdown_pct: Decimal = Decimal("0")
    sample_status: str = "INSUFFICIENT_SAMPLE"


class InformationItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: str
    source: str
    title: str
    event_type: str
    published_at: datetime
    first_observed_at: datetime
    reliability: str
    impact: str
    classification: str
    url: str | None = None
    is_hard_gate: bool = False
    blocks_entry: bool = False


class WorkbenchSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    generated_at: datetime
    decision: StrategyDecision | None
    active_proposal: TradeProposal | None
    accounts: tuple[PaperAccount, ...]
    positions: tuple[PaperPosition, ...]
    recent_trades: tuple[PaperTrade, ...]
    performance: dict[str, PerformanceSummary]
    information: tuple[InformationItem, ...]
    safety_notice: str


class AiDecisionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    completed_at: datetime
    symbol: str = "SOLUSDT"
    provider_symbol: str = "SOL-USD"
    venue_symbol: str = "SOL-USDT-SWAP"
    source: str
    rating: str
    action: str
    executive_summary: str
    investment_thesis: str
    entry_price: Decimal | None = None
    stop_loss: Decimal | None = None
    target_price: Decimal | None = None
    position_sizing: str | None = None
    time_horizon: str | None = None
    risk_level: str
    data_completeness: str
    models: tuple[str, ...] = ()
    elapsed_seconds: Decimal | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    evidence_available: tuple[str, ...] = ()


class AiDecisionHistoryItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    completed_at: datetime
    rating: str
    source: str
    elapsed_seconds: Decimal | None = None
    tokens_total: int = 0


class AiDecisionSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    available: bool
    state: AiDecisionState
    phase: str
    progress: int = Field(ge=0, le=100)
    started_at: datetime | None = None
    error: str | None = None
    logs: tuple[str, ...] = ()
    latest: AiDecisionResult | None = None
    history: tuple[AiDecisionHistoryItem, ...] = ()
    safety_notice: str = "AI 只生成研究建议，不具备订单执行权限。"


class AiDecisionReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    complete_report: str
    sections: dict[str, str]


class ApprovalRequest(BaseModel):
    approve: bool
    confirmation_text: str | None = None


class BacktestRequest(BaseModel):
    account_equity: Decimal = Field(default=Decimal("10000"), gt=0)
    fee_rate: Decimal = Field(default=Decimal("0.0005"), ge=0)
    slippage_rate: Decimal = Field(default=Decimal("0.001"), ge=0)


class BacktestReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    source: str
    strategy_version: str
    started_at: datetime
    finished_at: datetime
    bar_count: int
    performance: PerformanceSummary
    eligible_for_promotion: bool
    limitations: tuple[str, ...]
