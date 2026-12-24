from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from app.domain.models import MarketPriceSnapshot
from app.domain.trading import (
    AccountId,
    PaperAccount,
    PaperPosition,
    PaperTrade,
    PositionStatus,
    Side,
    StrategyDecision,
)
from app.persistence.database import Database

TAKER_FEE = Decimal("0.0005")
EXIT_SLIPPAGE = Decimal("0.001")


class PaperBrokerError(ValueError):
    pass


class PaperBroker:
    def __init__(self, database: Database) -> None:
        self.database = database

    def initialize(self) -> None:
        self.database.ensure_paper_accounts()
        now = datetime.now(UTC)
        for account in self.database.list_paper_accounts():
            rolled = self._roll_daily(account, now)
            if rolled != account:
                self.database.save_paper_account(rolled)

    def open_from_decision(
        self,
        *,
        account_id: AccountId,
        decision: StrategyDecision,
        snapshot: MarketPriceSnapshot,
    ) -> PaperPosition:
        now = datetime.now(UTC)
        if decision.side is None or decision.quantity is None or decision.stop_price is None:
            raise PaperBrokerError("Decision is not actionable")
        if now >= decision.expires_at:
            raise PaperBrokerError("SIGNAL_EXPIRED")
        if snapshot.source != decision.source:
            raise PaperBrokerError("DATA_SOURCE_CHANGED")
        if snapshot.spread_pct > Decimal("0.05"):
            raise PaperBrokerError("SPREAD_LIMIT_EXCEEDED")
        if any(item.account_id == account_id for item in self.database.list_positions()):
            raise PaperBrokerError("ACCOUNT_ALREADY_HAS_OPEN_POSITION")
        account = self.database.load_paper_account(account_id)
        if account is None or not account.new_entries_allowed:
            raise PaperBrokerError("ACCOUNT_RISK_LOCKED")
        account = self._roll_daily(account, now)
        fill = snapshot.ask_price if decision.side == Side.LONG else snapshot.bid_price
        quantity = decision.quantity
        notional = fill * quantity
        fee = notional * TAKER_FEE
        initial_r = abs(fill - decision.stop_price)
        position = PaperPosition(
            position_id=str(uuid4()),
            account_id=account_id,
            source=snapshot.source,
            signal_id=decision.signal_id,
            side=decision.side,
            quantity=quantity,
            remaining_quantity=quantity,
            entry_price=fill,
            initial_stop=decision.stop_price,
            current_stop=decision.stop_price,
            initial_r=initial_r,
            highest_close=fill,
            lowest_close=fill,
            opened_at=now,
            updated_at=now,
            fees_paid=fee,
            next_funding_at=snapshot.next_funding_at,
        )
        updated_account = account.model_copy(
            update={
                "cash_balance": account.cash_balance - fee,
                "equity": account.equity - fee,
                "total_fees": account.total_fees + fee,
                "updated_at": now,
            }
        )
        self.database.save_position(position)
        self.database.save_paper_account(updated_account)
        self.database.append_ledger(
            account_id=account_id,
            entry_type="ENTRY_FEE",
            amount=str(-fee),
            balance_after=str(updated_account.cash_balance),
            reference_id=position.position_id,
        )
        self.database.append_audit_event(
            category="PAPER_TRADING",
            action="POSITION_OPENED",
            entity_type="PAPER_POSITION",
            entity_id=position.position_id,
            actor_type="SYSTEM" if account_id == AccountId.SYSTEM_SHADOW else "USER",
            actor_id=account_id.value,
            payload={
                "account_id": account_id.value,
                "side": decision.side.value,
                "quantity": str(quantity),
                "fill_price": str(fill),
                "stop_price": str(decision.stop_price),
                "source": snapshot.source,
            },
        )
        return position

    def update_positions(
        self,
        *,
        snapshot: MarketPriceSnapshot,
        latest_close: Decimal,
        latest_atr: Decimal,
    ) -> None:
        for position in self.database.list_positions():
            if position.source != snapshot.source:
                continue
            mark = snapshot.mark_price
            stop_hit = (position.side == Side.LONG and mark <= position.current_stop) or (
                position.side == Side.SHORT and mark >= position.current_stop
            )
            if stop_hit:
                self._close(position, snapshot, "STOP_MARKET")
                continue
            age = datetime.now(UTC) - position.opened_at
            progress = (
                mark - position.entry_price
                if position.side == Side.LONG
                else position.entry_price - mark
            )
            if age >= timedelta(hours=48) and progress < Decimal("0.5") * position.initial_r:
                self._close(position, snapshot, "TIME_EXIT_48H")
                continue
            if age >= timedelta(days=7):
                self._close(position, snapshot, "TIME_EXIT_7D")
                continue
            highest = max(position.highest_close, latest_close)
            lowest = min(position.lowest_close, latest_close)
            reached_1r = position.reached_1r or progress >= position.initial_r
            reduced = position.reduced_at_2r
            current_stop = position.current_stop
            funding_paid = position.funding_paid
            next_funding_at = position.next_funding_at
            if next_funding_at is not None and snapshot.next_funding_at > next_funding_at:
                funding_cost = self._apply_funding(position, snapshot)
                funding_paid += funding_cost
                next_funding_at = snapshot.next_funding_at
            if reached_1r:
                fee_buffer = position.entry_price * TAKER_FEE * Decimal("2")
                break_even = (
                    position.entry_price + fee_buffer
                    if position.side == Side.LONG
                    else position.entry_price - fee_buffer
                )
                current_stop = (
                    max(current_stop, break_even)
                    if position.side == Side.LONG
                    else min(current_stop, break_even)
                )
            remaining = position.remaining_quantity
            if not reduced and progress >= Decimal("2") * position.initial_r:
                close_quantity = position.quantity * Decimal("0.5")
                remaining -= close_quantity
                partial_pnl = self._realize_partial(
                    position, snapshot, close_quantity, "TAKE_PROFIT_2R"
                )
                reduced = True
            else:
                partial_pnl = Decimal("0")
            if reduced:
                chandelier = (
                    highest - Decimal("2.5") * latest_atr
                    if position.side == Side.LONG
                    else lowest + Decimal("2.5") * latest_atr
                )
                current_stop = (
                    max(current_stop, chandelier)
                    if position.side == Side.LONG
                    else min(current_stop, chandelier)
                )
            updated = position.model_copy(
                update={
                    "remaining_quantity": remaining,
                    "current_stop": current_stop,
                    "highest_close": highest,
                    "lowest_close": lowest,
                    "reached_1r": reached_1r,
                    "reduced_at_2r": reduced,
                    "realized_partial_pnl": position.realized_partial_pnl + partial_pnl,
                    "funding_paid": funding_paid,
                    "next_funding_at": next_funding_at,
                    "updated_at": datetime.now(UTC),
                }
            )
            self.database.save_position(updated)
            self._mark_account(updated, snapshot)

    def _exit_price(self, position: PaperPosition, snapshot: MarketPriceSnapshot) -> Decimal:
        if position.side == Side.LONG:
            return snapshot.bid_price * (Decimal("1") - EXIT_SLIPPAGE)
        return snapshot.ask_price * (Decimal("1") + EXIT_SLIPPAGE)

    def _pnl(self, position: PaperPosition, price: Decimal, quantity: Decimal) -> Decimal:
        direction = Decimal("1") if position.side == Side.LONG else Decimal("-1")
        return (price - position.entry_price) * quantity * direction

    def _realize_partial(
        self,
        position: PaperPosition,
        snapshot: MarketPriceSnapshot,
        quantity: Decimal,
        reason: str,
    ) -> Decimal:
        account = self.database.load_paper_account(position.account_id)
        if account is None:
            raise PaperBrokerError("Paper account missing")
        account = self._roll_daily(account, datetime.now(UTC))
        price = self._exit_price(position, snapshot)
        fee = price * quantity * TAKER_FEE
        pnl = self._pnl(position, price, quantity) - fee
        updated = account.model_copy(
            update={
                "cash_balance": account.cash_balance + pnl,
                "realized_pnl": account.realized_pnl + pnl,
                "total_fees": account.total_fees + fee,
                "updated_at": datetime.now(UTC),
            }
        )
        self.database.save_paper_account(updated)
        self.database.append_ledger(
            account_id=position.account_id,
            entry_type=reason,
            amount=str(pnl),
            balance_after=str(updated.cash_balance),
            reference_id=position.position_id,
        )
        return pnl

    def _apply_funding(self, position: PaperPosition, snapshot: MarketPriceSnapshot) -> Decimal:
        account = self.database.load_paper_account(position.account_id)
        if account is None:
            return Decimal("0")
        account = self._roll_daily(account, datetime.now(UTC))
        direction = Decimal("1") if position.side == Side.LONG else Decimal("-1")
        payment = (
            snapshot.mark_price * position.remaining_quantity * snapshot.funding_rate * direction
        )
        updated = account.model_copy(
            update={
                "cash_balance": account.cash_balance - payment,
                "total_funding": account.total_funding + payment,
                "updated_at": datetime.now(UTC),
            }
        )
        self.database.save_paper_account(updated)
        self.database.append_ledger(
            account_id=position.account_id,
            entry_type="FUNDING",
            amount=str(-payment),
            balance_after=str(updated.cash_balance),
            reference_id=position.position_id,
        )
        return payment

    def _close(
        self, position: PaperPosition, snapshot: MarketPriceSnapshot, reason: str
    ) -> PaperTrade:
        account = self.database.load_paper_account(position.account_id)
        if account is None:
            raise PaperBrokerError("Paper account missing")
        account = self._roll_daily(account, datetime.now(UTC))
        price = self._exit_price(position, snapshot)
        quantity = position.remaining_quantity
        fee = price * quantity * TAKER_FEE
        pnl = self._pnl(position, price, quantity) - fee
        now = datetime.now(UTC)
        total_net = pnl + position.realized_partial_pnl - position.fees_paid - position.funding_paid
        risk_value = position.initial_r * position.quantity
        trade = PaperTrade(
            trade_id=str(uuid4()),
            account_id=position.account_id,
            side=position.side,
            quantity=position.quantity,
            entry_price=position.entry_price,
            exit_price=price,
            opened_at=position.opened_at,
            closed_at=now,
            net_pnl=total_net,
            r_multiple=total_net / risk_value if risk_value else Decimal("0"),
            exit_reason=reason,
        )
        updated_cash = account.cash_balance + pnl
        high_water = max(account.high_water_mark, updated_cash)
        drawdown = (updated_cash - high_water) / high_water * Decimal("100")
        daily_pct = (
            (updated_cash - account.daily_start_equity)
            / account.daily_start_equity
            * Decimal("100")
        )
        halt_reason = None
        entries_allowed = True
        if drawdown <= Decimal("-5"):
            halt_reason = "MAX_DRAWDOWN_5_PERCENT"
            entries_allowed = False
        elif daily_pct <= Decimal("-0.75"):
            halt_reason = "DAILY_LOSS_LOCK"
            entries_allowed = False
        updated_account = account.model_copy(
            update={
                "cash_balance": updated_cash,
                "equity": updated_cash,
                "unrealized_pnl": Decimal("0"),
                "realized_pnl": account.realized_pnl + pnl,
                "total_fees": account.total_fees + fee,
                "high_water_mark": high_water,
                "drawdown_pct": drawdown,
                "daily_pnl_pct": daily_pct,
                "new_entries_allowed": entries_allowed,
                "halt_reason": halt_reason,
                "updated_at": now,
            }
        )
        self.database.save_position(
            position.model_copy(update={"status": PositionStatus.CLOSED, "updated_at": now})
        )
        self.database.save_trade(trade)
        self.database.save_paper_account(updated_account)
        self.database.append_ledger(
            account_id=position.account_id,
            entry_type=reason,
            amount=str(pnl),
            balance_after=str(updated_cash),
            reference_id=position.position_id,
        )
        self.database.append_audit_event(
            category="PAPER_TRADING",
            action="POSITION_CLOSED",
            entity_type="PAPER_POSITION",
            entity_id=position.position_id,
            payload={"reason": reason, "net_pnl": str(total_net), "exit_price": str(price)},
        )
        return trade

    def _mark_account(self, position: PaperPosition, snapshot: MarketPriceSnapshot) -> None:
        account = self.database.load_paper_account(position.account_id)
        if account is None:
            return
        account = self._roll_daily(account, datetime.now(UTC))
        unrealized = self._pnl(position, snapshot.mark_price, position.remaining_quantity)
        equity = account.cash_balance + unrealized
        high_water = max(account.high_water_mark, equity)
        drawdown = (equity - high_water) / high_water * Decimal("100")
        daily_pct = (
            (equity - account.daily_start_equity) / account.daily_start_equity * Decimal("100")
        )
        self.database.save_paper_account(
            account.model_copy(
                update={
                    "equity": equity,
                    "unrealized_pnl": unrealized,
                    "high_water_mark": high_water,
                    "drawdown_pct": drawdown,
                    "daily_pnl_pct": daily_pct,
                    "updated_at": datetime.now(UTC),
                }
            )
        )

    @staticmethod
    def _roll_daily(account: PaperAccount, now: datetime) -> PaperAccount:
        today = now.date().isoformat()
        if account.daily_anchor_date == today:
            return account
        drawdown_halt = account.drawdown_pct <= Decimal("-5")
        return account.model_copy(
            update={
                "daily_anchor_date": today,
                "daily_start_equity": account.equity,
                "daily_pnl_pct": Decimal("0"),
                "new_entries_allowed": not drawdown_halt,
                "halt_reason": "MAX_DRAWDOWN_5_PERCENT" if drawdown_halt else None,
                "updated_at": now,
            }
        )
