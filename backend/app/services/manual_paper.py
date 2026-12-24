# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from threading import RLock
from uuid import uuid4

from app.domain.models import MarketPriceSnapshot
from app.domain.trading import (
    AccountId,
    ManualOrderPriceUpdate,
    ManualOrderRequest,
    ManualOrderStatus,
    ManualOrderType,
    ManualPaperOrder,
    ManualPaperPosition,
    ManualPositionStatus,
    ManualProtectionUpdate,
    ManualTerminalSnapshot,
    PaperAccount,
    Side,
)
from app.persistence.database import Database

TAKER_FEE = Decimal("0.0005")
MARKET_SLIPPAGE = Decimal("0.001")
MAINTENANCE_MARGIN_RATE = Decimal("0.005")


class ManualPaperError(ValueError):
    pass


class ManualPaperExchange:
    def __init__(self, database: Database) -> None:
        self.database = database
        self._lock = RLock()
        self._snapshot: MarketPriceSnapshot | None = None

    def initialize(self) -> None:
        self.database.ensure_paper_accounts()

    def on_market(self, snapshot: MarketPriceSnapshot) -> None:
        with self._lock:
            self._snapshot = snapshot
            self._match_open_orders(snapshot)
            self._mark_and_protect_position(snapshot)

    def snapshot(self) -> ManualTerminalSnapshot:
        with self._lock:
            account = self._account()
            position = self.database.load_open_manual_position()
            used_margin = position.isolated_margin if position else Decimal("0")
            return ManualTerminalSnapshot(
                generated_at=datetime.now(UTC),
                account=account,
                available_balance=max(account.cash_balance - used_margin, Decimal("0")),
                used_margin=used_margin,
                source=self._snapshot.source if self._snapshot else "UNAVAILABLE",
                mark_price=self._snapshot.mark_price if self._snapshot else None,
                position=position,
                open_orders=tuple(
                    self.database.list_manual_orders(status=ManualOrderStatus.OPEN, limit=50)
                ),
                recent_orders=tuple(self.database.list_manual_orders(limit=50)),
            )

    def set_capital(self, equity: Decimal) -> ManualTerminalSnapshot:
        with self._lock:
            if self.database.load_open_manual_position() is not None:
                raise ManualPaperError("CLOSE_POSITION_BEFORE_CAPITAL_RESET")
            if self.database.list_manual_orders(status=ManualOrderStatus.OPEN, limit=1):
                raise ManualPaperError("CANCEL_ORDERS_BEFORE_CAPITAL_RESET")
            previous = self._account()
            now = datetime.now(UTC)
            updated = PaperAccount(
                account_id=AccountId.MANUAL_PAPER,
                initial_equity=equity,
                cash_balance=equity,
                equity=equity,
                high_water_mark=equity,
                daily_start_equity=equity,
                daily_anchor_date=now.date().isoformat(),
                updated_at=now,
            )
            self.database.save_paper_account(updated)
            self.database.append_ledger(
                account_id=AccountId.MANUAL_PAPER,
                entry_type="CAPITAL_RESET",
                amount=str(equity - previous.equity),
                balance_after=str(equity),
                reference_id=str(uuid4()),
                payload={"previous_equity": str(previous.equity)},
            )
            self._audit(
                "CAPITAL_RESET",
                "MANUAL_PAPER_ACCOUNT",
                "MANUAL_PAPER",
                {"previous_equity": str(previous.equity), "new_equity": str(equity)},
            )
            return self.snapshot()

    def submit_order(self, request: ManualOrderRequest) -> ManualPaperOrder:
        with self._lock:
            snapshot = self._require_snapshot()
            if self.database.load_open_manual_position() is not None:
                raise ManualPaperError("MANUAL_POSITION_ALREADY_OPEN")
            reference = request.price or request.trigger_price or snapshot.mark_price
            self._validate_protection(
                side=request.side,
                take_profit=request.take_profit,
                stop_loss=request.stop_loss,
                reference=reference,
            )
            now = datetime.now(UTC)
            order = ManualPaperOrder(
                order_id=str(uuid4()),
                source=snapshot.source,
                side=request.side,
                order_type=request.order_type,
                status=(
                    ManualOrderStatus.FILLED
                    if request.order_type is ManualOrderType.MARKET
                    else ManualOrderStatus.OPEN
                ),
                quantity=request.quantity,
                leverage=request.leverage,
                price=request.price,
                trigger_price=request.trigger_price,
                take_profit=request.take_profit,
                stop_loss=request.stop_loss,
                created_at=now,
                updated_at=now,
            )
            if request.order_type is ManualOrderType.MARKET:
                order = self._fill(order, snapshot)
            else:
                self.database.save_manual_order(order)
                self._audit_order("ORDER_SUBMITTED", order)
                self._match_open_orders(snapshot)
                order = self.database.load_manual_order(order.order_id) or order
            return order

    def cancel_order(self, order_id: str) -> ManualPaperOrder:
        with self._lock:
            order = self._open_order(order_id)
            updated = order.model_copy(
                update={"status": ManualOrderStatus.CANCELLED, "updated_at": datetime.now(UTC)}
            )
            self.database.save_manual_order(updated)
            self._audit_order("ORDER_CANCELLED", updated)
            return updated

    def move_order(self, order_id: str, update: ManualOrderPriceUpdate) -> ManualPaperOrder:
        with self._lock:
            order = self._open_order(order_id)
            changes: dict[str, object] = {"updated_at": datetime.now(UTC)}
            if order.order_type is ManualOrderType.LIMIT:
                changes["price"] = update.price
            elif order.order_type is ManualOrderType.STOP_MARKET:
                changes["trigger_price"] = update.price
            else:
                raise ManualPaperError("MARKET_ORDER_CANNOT_BE_MOVED")
            updated = order.model_copy(update=changes)
            self.database.save_manual_order(updated)
            self._audit_order("ORDER_PRICE_MOVED", updated, {"new_price": str(update.price)})
            if self._snapshot is not None:
                self._match_open_orders(self._snapshot)
            return self.database.load_manual_order(order_id) or updated

    def update_protection(self, update: ManualProtectionUpdate) -> ManualPaperPosition:
        with self._lock:
            position = self._open_position()
            snapshot = self._require_snapshot()
            if position.source != snapshot.source:
                raise ManualPaperError("DATA_SOURCE_CHANGED")
            self._validate_protection(
                side=position.side,
                take_profit=update.take_profit,
                stop_loss=update.stop_loss,
                reference=snapshot.mark_price,
            )
            updated = position.model_copy(
                update={
                    "take_profit": update.take_profit,
                    "stop_loss": update.stop_loss,
                    "updated_at": datetime.now(UTC),
                }
            )
            self.database.save_manual_position(updated)
            self._audit(
                "PROTECTION_MOVED",
                "MANUAL_POSITION",
                updated.position_id,
                {
                    "take_profit": str(update.take_profit) if update.take_profit else None,
                    "stop_loss": str(update.stop_loss) if update.stop_loss else None,
                },
            )
            return updated

    def close_position(self) -> ManualPaperPosition:
        with self._lock:
            return self._close(self._open_position(), self._require_snapshot(), "USER_MARKET_CLOSE")

    def _match_open_orders(self, snapshot: MarketPriceSnapshot) -> None:
        if self.database.load_open_manual_position() is not None:
            return
        for order in reversed(
            self.database.list_manual_orders(status=ManualOrderStatus.OPEN, limit=100)
        ):
            if order.source != snapshot.source:
                continue
            triggered = False
            if order.order_type is ManualOrderType.LIMIT and order.price is not None:
                triggered = (
                    snapshot.ask_price <= order.price
                    if order.side is Side.LONG
                    else snapshot.bid_price >= order.price
                )
            elif (
                order.order_type is ManualOrderType.STOP_MARKET
                and order.trigger_price is not None
            ):
                triggered = (
                    snapshot.mark_price >= order.trigger_price
                    if order.side is Side.LONG
                    else snapshot.mark_price <= order.trigger_price
                )
            if triggered:
                self._fill(order, snapshot)
                break

    def _fill(
        self,
        order: ManualPaperOrder,
        snapshot: MarketPriceSnapshot,
    ) -> ManualPaperOrder:
        if self.database.load_open_manual_position() is not None:
            return self._reject(order, "MANUAL_POSITION_ALREADY_OPEN")
        fill_price = self._entry_price(order, snapshot)
        notional = fill_price * order.quantity
        margin = notional / Decimal(order.leverage)
        fee = notional * TAKER_FEE
        account = self._account()
        if margin + fee > account.cash_balance:
            return self._reject(order, "INSUFFICIENT_PAPER_BALANCE")
        now = datetime.now(UTC)
        liquidation = self._liquidation_price(fill_price, order.side, order.leverage)
        position = ManualPaperPosition(
            position_id=str(uuid4()),
            source=snapshot.source,
            side=order.side,
            quantity=order.quantity,
            entry_price=fill_price,
            leverage=order.leverage,
            isolated_margin=margin,
            liquidation_price=liquidation,
            take_profit=order.take_profit,
            stop_loss=order.stop_loss,
            fees_paid=fee,
            opened_at=now,
            updated_at=now,
        )
        filled = order.model_copy(
            update={
                "status": ManualOrderStatus.FILLED,
                "average_fill_price": fill_price,
                "filled_quantity": order.quantity,
                "fee_paid": fee,
                "filled_at": now,
                "updated_at": now,
            }
        )
        updated_account = account.model_copy(
            update={
                "cash_balance": account.cash_balance - fee,
                "equity": account.equity - fee,
                "total_fees": account.total_fees + fee,
                "updated_at": now,
            }
        )
        self.database.save_manual_order(filled)
        self.database.save_manual_position(position)
        self._cancel_other_entry_orders(order.order_id)
        self.database.save_paper_account(updated_account)
        self.database.append_ledger(
            account_id=AccountId.MANUAL_PAPER,
            entry_type="MANUAL_ENTRY_FEE",
            amount=str(-fee),
            balance_after=str(updated_account.cash_balance),
            reference_id=position.position_id,
            payload={"order_id": order.order_id, "margin": str(margin)},
        )
        self._audit_order(
            "ORDER_FILLED",
            filled,
            {"fill_price": str(fill_price), "position_id": position.position_id},
        )
        return filled

    def _mark_and_protect_position(self, snapshot: MarketPriceSnapshot) -> None:
        position = self.database.load_open_manual_position()
        if position is None or position.source != snapshot.source:
            return
        mark = snapshot.mark_price
        take_profit_hit = position.take_profit is not None and (
            mark >= position.take_profit
            if position.side is Side.LONG
            else mark <= position.take_profit
        )
        stop_loss_hit = position.stop_loss is not None and (
            mark <= position.stop_loss
            if position.side is Side.LONG
            else mark >= position.stop_loss
        )
        liquidation_hit = (
            mark <= position.liquidation_price
            if position.side is Side.LONG
            else mark >= position.liquidation_price
        )
        if liquidation_hit:
            self._close(position, snapshot, "SIMULATED_LIQUIDATION")
            return
        if stop_loss_hit:
            self._close(position, snapshot, "STOP_LOSS")
            return
        if take_profit_hit:
            self._close(position, snapshot, "TAKE_PROFIT")
            return
        unrealized = self._pnl(position, mark)
        updated = position.model_copy(
            update={"unrealized_pnl": unrealized, "updated_at": datetime.now(UTC)}
        )
        self.database.save_manual_position(updated)
        account = self._account()
        equity = account.cash_balance + unrealized
        self.database.save_paper_account(
            account.model_copy(
                update={
                    "equity": equity,
                    "unrealized_pnl": unrealized,
                    "high_water_mark": max(account.high_water_mark, equity),
                    "updated_at": datetime.now(UTC),
                }
            )
        )

    def _close(
        self,
        position: ManualPaperPosition,
        snapshot: MarketPriceSnapshot,
        reason: str,
    ) -> ManualPaperPosition:
        if position.source != snapshot.source:
            raise ManualPaperError("DATA_SOURCE_CHANGED")
        exit_price = (
            snapshot.bid_price * (Decimal("1") - MARKET_SLIPPAGE)
            if position.side is Side.LONG
            else snapshot.ask_price * (Decimal("1") + MARKET_SLIPPAGE)
        )
        gross_pnl = self._pnl(position, exit_price)
        exit_fee = exit_price * position.quantity * TAKER_FEE
        net_after_entry = gross_pnl - exit_fee
        now = datetime.now(UTC)
        account = self._account()
        cash = account.cash_balance + net_after_entry
        high_water = max(account.high_water_mark, cash)
        closed = position.model_copy(
            update={
                "status": ManualPositionStatus.CLOSED,
                "unrealized_pnl": Decimal("0"),
                "realized_pnl": gross_pnl - position.fees_paid - exit_fee,
                "fees_paid": position.fees_paid + exit_fee,
                "closed_at": now,
                "updated_at": now,
                "close_price": exit_price,
                "close_reason": reason,
            }
        )
        updated_account = account.model_copy(
            update={
                "cash_balance": cash,
                "equity": cash,
                "realized_pnl": account.realized_pnl + net_after_entry - position.fees_paid,
                "unrealized_pnl": Decimal("0"),
                "total_fees": account.total_fees + exit_fee,
                "high_water_mark": high_water,
                "drawdown_pct": (cash - high_water) / high_water * Decimal("100"),
                "updated_at": now,
            }
        )
        self.database.save_manual_position(closed)
        self.database.save_paper_account(updated_account)
        self.database.append_ledger(
            account_id=AccountId.MANUAL_PAPER,
            entry_type=reason,
            amount=str(net_after_entry),
            balance_after=str(cash),
            reference_id=position.position_id,
            payload={"exit_price": str(exit_price)},
        )
        self._audit(
            "POSITION_CLOSED",
            "MANUAL_POSITION",
            position.position_id,
            {"reason": reason, "exit_price": str(exit_price)},
        )
        return closed

    def _cancel_other_entry_orders(self, filled_order_id: str) -> None:
        now = datetime.now(UTC)
        for pending in self.database.list_manual_orders(
            status=ManualOrderStatus.OPEN,
            limit=100,
        ):
            if pending.order_id == filled_order_id:
                continue
            cancelled = pending.model_copy(
                update={
                    "status": ManualOrderStatus.CANCELLED,
                    "reject_reason": "ANOTHER_ENTRY_FILLED",
                    "updated_at": now,
                }
            )
            self.database.save_manual_order(cancelled)
            self._audit_order(
                "ORDER_CANCELLED",
                cancelled,
                {"reason": "ANOTHER_ENTRY_FILLED"},
            )

    @staticmethod
    def _entry_price(order: ManualPaperOrder, snapshot: MarketPriceSnapshot) -> Decimal:
        if order.order_type is ManualOrderType.LIMIT and order.price is not None:
            if order.side is Side.LONG:
                return min(order.price, snapshot.ask_price)
            return max(order.price, snapshot.bid_price)
        if order.side is Side.LONG:
            return snapshot.ask_price * (Decimal("1") + MARKET_SLIPPAGE)
        return snapshot.bid_price * (Decimal("1") - MARKET_SLIPPAGE)

    @staticmethod
    def _liquidation_price(entry: Decimal, side: Side, leverage: int) -> Decimal:
        leverage_decimal = Decimal(leverage)
        if side is Side.LONG:
            return max(
                entry * (Decimal("1") - Decimal("1") / leverage_decimal + MAINTENANCE_MARGIN_RATE),
                Decimal("0"),
            )
        return entry * (
            Decimal("1") + Decimal("1") / leverage_decimal - MAINTENANCE_MARGIN_RATE
        )

    @staticmethod
    def _validate_protection(
        *,
        side: Side,
        take_profit: Decimal | None,
        stop_loss: Decimal | None,
        reference: Decimal,
    ) -> None:
        if side is Side.LONG:
            if take_profit is not None and take_profit <= reference:
                raise ManualPaperError("LONG_TAKE_PROFIT_MUST_BE_ABOVE_REFERENCE")
            if stop_loss is not None and stop_loss >= reference:
                raise ManualPaperError("LONG_STOP_LOSS_MUST_BE_BELOW_REFERENCE")
        else:
            if take_profit is not None and take_profit >= reference:
                raise ManualPaperError("SHORT_TAKE_PROFIT_MUST_BE_BELOW_REFERENCE")
            if stop_loss is not None and stop_loss <= reference:
                raise ManualPaperError("SHORT_STOP_LOSS_MUST_BE_ABOVE_REFERENCE")

    @staticmethod
    def _pnl(position: ManualPaperPosition, price: Decimal) -> Decimal:
        direction = Decimal("1") if position.side is Side.LONG else Decimal("-1")
        return (price - position.entry_price) * position.quantity * direction

    def _reject(self, order: ManualPaperOrder, reason: str) -> ManualPaperOrder:
        rejected = order.model_copy(
            update={
                "status": ManualOrderStatus.REJECTED,
                "reject_reason": reason,
                "updated_at": datetime.now(UTC),
            }
        )
        self.database.save_manual_order(rejected)
        self._audit_order("ORDER_REJECTED", rejected, {"reason": reason})
        return rejected

    def _account(self) -> PaperAccount:
        account = self.database.load_paper_account(AccountId.MANUAL_PAPER)
        if account is None:
            raise ManualPaperError("MANUAL_PAPER_ACCOUNT_MISSING")
        return account

    def _require_snapshot(self) -> MarketPriceSnapshot:
        if self._snapshot is None:
            raise ManualPaperError("MARKET_SNAPSHOT_MISSING")
        return self._snapshot

    def _open_order(self, order_id: str) -> ManualPaperOrder:
        order = self.database.load_manual_order(order_id)
        if order is None:
            raise ManualPaperError("ORDER_NOT_FOUND")
        if order.status is not ManualOrderStatus.OPEN:
            raise ManualPaperError("ORDER_NOT_OPEN")
        return order

    def _open_position(self) -> ManualPaperPosition:
        position = self.database.load_open_manual_position()
        if position is None:
            raise ManualPaperError("POSITION_NOT_FOUND")
        return position

    def _audit_order(
        self,
        action: str,
        order: ManualPaperOrder,
        extra: dict[str, object] | None = None,
    ) -> None:
        payload: dict[str, object] = {
            "side": order.side.value,
            "order_type": order.order_type.value,
            "status": order.status.value,
            "quantity": str(order.quantity),
            "source": order.source,
        }
        payload.update(extra or {})
        self._audit(action, "MANUAL_ORDER", order.order_id, payload)

    def _audit(
        self,
        action: str,
        entity_type: str,
        entity_id: str,
        payload: dict[str, object],
    ) -> None:
        self.database.append_audit_event(
            category="MANUAL_PAPER_TRADING",
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_type="LOCAL_USER",
            actor_id="desktop-ui",
            payload=payload,
        )
