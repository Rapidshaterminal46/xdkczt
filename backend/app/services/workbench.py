# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from contextlib import suppress
from datetime import UTC, datetime
from threading import RLock

from app.domain.models import MarketOverview
from app.domain.trading import (
    AccountId,
    ApprovalRequest,
    BacktestReport,
    BacktestRequest,
    Decision,
    ProposalStatus,
    TradeProposal,
    WorkbenchSnapshot,
)
from app.persistence.database import Database
from app.services.analysis import build_proposal, summarize_performance
from app.services.backtest import run_bar_backtest
from app.services.indicators import IndicatorError, calculate_indicators
from app.services.information import InformationService
from app.services.manual_paper import ManualPaperExchange
from app.services.paper_broker import PaperBroker, PaperBrokerError
from app.services.strategy import evaluate_strategy


class WorkbenchService:
    def __init__(self, database: Database, information: InformationService) -> None:
        self.database = database
        self.information = information
        self.broker = PaperBroker(database)
        self.manual = ManualPaperExchange(database)
        self._lock = RLock()
        self._market: MarketOverview | None = None
        self._decision = None

    def initialize(self) -> None:
        self.broker.initialize()
        self.manual.initialize()
        self.information.initialize()

    def on_market_refresh(self, market: MarketOverview) -> None:
        with self._lock:
            self._market = market
            if market.price is None:
                return
            self.manual.on_market(market.price)
            source = market.price.source
            klines_1h = self.database.load_closed_klines(
                symbol="SOLUSDT", interval="1h", source=source, limit=500
            )
            klines_4h = self.database.load_closed_klines(
                symbol="SOLUSDT", interval="4h", source=source, limit=500
            )
            try:
                indicators = calculate_indicators(klines_1h, klines_4h)
            except IndicatorError:
                return
            self.broker.update_positions(
                snapshot=market.price,
                latest_close=indicators.close_1h,
                latest_atr=indicators.atr14_1h,
            )
            account = self.database.load_paper_account(AccountId.SYSTEM_SHADOW)
            if account is None:
                return
            macro_clear = self.information.macro_clear(practice_mode=not market.evaluation_eligible)
            decision = evaluate_strategy(
                market=market,
                indicators=indicators,
                account=account,
                macro_clear=macro_clear,
            )
            self._decision = decision
            trades = [
                item
                for item in self.database.list_trades()
                if item.account_id == AccountId.SYSTEM_SHADOW
            ]
            proposal = build_proposal(decision, summarize_performance(trades))
            existing = self.database.load_latest_proposal()
            if existing is not None and existing.signal_id == proposal.signal_id:
                if existing.status in {ProposalStatus.PENDING, ProposalStatus.BLOCKED}:
                    proposal = proposal.model_copy(update={"proposal_id": existing.proposal_id})
                    self.database.save_proposal(proposal)
            else:
                self.database.save_proposal(proposal)
            if decision.decision in {Decision.LONG, Decision.SHORT}:
                with suppress(PaperBrokerError):
                    self.broker.open_from_decision(
                        account_id=AccountId.SYSTEM_SHADOW,
                        decision=decision,
                        snapshot=market.price,
                    )

    def snapshot(self) -> WorkbenchSnapshot:
        with self._lock:
            trades = self.database.list_trades(limit=50)
            performance = {
                account_id.value: summarize_performance(
                    [trade for trade in trades if trade.account_id == account_id]
                )
                for account_id in AccountId
            }
            return WorkbenchSnapshot(
                generated_at=datetime.now(UTC),
                decision=self._decision,
                active_proposal=self.database.load_latest_proposal(),
                accounts=tuple(self.database.list_paper_accounts()),
                positions=tuple(self.database.list_positions()),
                recent_trades=tuple(trades[:20]),
                performance=performance,
                information=tuple(self.information.list_items()),
                safety_notice="仅使用虚拟资金。系统不包含交易所账户或真实订单能力。",
            )

    def decide_proposal(self, proposal_id: str, request: ApprovalRequest) -> TradeProposal:
        with self._lock:
            proposal = self.database.load_latest_proposal()
            if proposal is None or proposal.proposal_id != proposal_id:
                raise PaperBrokerError("PROPOSAL_NOT_FOUND")
            if proposal.status != ProposalStatus.PENDING:
                raise PaperBrokerError("PROPOSAL_NOT_PENDING")
            now = datetime.now(UTC)
            if now >= proposal.expires_at:
                expired = proposal.model_copy(update={"status": ProposalStatus.EXPIRED})
                self.database.save_proposal(expired)
                return expired
            if not request.approve:
                rejected = proposal.model_copy(update={"status": ProposalStatus.REJECTED})
                self.database.save_proposal(rejected)
                return rejected
            if request.confirmation_text != "确认模拟开仓":
                raise PaperBrokerError("CONFIRMATION_TEXT_REQUIRED")
            if self._market is None or self._market.price is None:
                raise PaperBrokerError("MARKET_SNAPSHOT_MISSING")
            source = self._market.price.source
            klines_1h = self.database.load_closed_klines(
                symbol="SOLUSDT", interval="1h", source=source, limit=500
            )
            klines_4h = self.database.load_closed_klines(
                symbol="SOLUSDT", interval="4h", source=source, limit=500
            )
            try:
                indicators = calculate_indicators(klines_1h, klines_4h)
            except IndicatorError as exc:
                raise PaperBrokerError("INDICATOR_WARMUP_INCOMPLETE") from exc
            account = self.database.load_paper_account(AccountId.USER_PAPER)
            if account is None:
                raise PaperBrokerError("PAPER_ACCOUNT_MISSING")
            fresh_decision = evaluate_strategy(
                market=self._market,
                indicators=indicators,
                account=account,
                macro_clear=self.information.macro_clear(
                    practice_mode=not self._market.evaluation_eligible
                ),
            )
            if (
                fresh_decision.signal_id != proposal.signal_id
                or fresh_decision.decision not in {Decision.LONG, Decision.SHORT}
                or fresh_decision.side != proposal.decision.side
            ):
                raise PaperBrokerError("HARD_GATES_CHANGED")
            self.broker.open_from_decision(
                account_id=AccountId.USER_PAPER,
                decision=fresh_decision,
                snapshot=self._market.price,
            )
            approved = proposal.model_copy(
                update={
                    "status": ProposalStatus.APPROVED,
                    "approved_at": now,
                    "decision": fresh_decision,
                }
            )
            self.database.save_proposal(approved)
            return approved

    def run_backtest(self, request: BacktestRequest) -> BacktestReport:
        market = self._market
        source = market.data_mode if market else "UNAVAILABLE"
        klines_1h = self.database.load_closed_klines(
            symbol="SOLUSDT", interval="1h", source=source, limit=5000
        )
        klines_4h = self.database.load_closed_klines(
            symbol="SOLUSDT", interval="4h", source=source, limit=2000
        )
        report = run_bar_backtest(
            klines_1h=klines_1h,
            klines_4h=klines_4h,
            request=request,
            source=source,
            evaluation_eligible=bool(market and market.evaluation_eligible),
        )
        self.database.save_backtest_report(report)
        return report
