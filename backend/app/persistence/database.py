# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.config import RuntimeEnvironment
from app.domain.models import (
    AuditEvent,
    CapabilityStatus,
    ClosedKline,
    ExecutionMode,
    KlineReadiness,
    MarketConnectionMode,
    MarketConnectionSettings,
    MarketPriceSnapshot,
    SystemState,
    SystemStatus,
)
from app.domain.trading import (
    AccountId,
    BacktestReport,
    InformationItem,
    ManualOrderStatus,
    ManualPaperOrder,
    ManualPaperPosition,
    ManualPositionStatus,
    PaperAccount,
    PaperPosition,
    PaperTrade,
    PositionStatus,
    TradeProposal,
)


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = FULL")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            yield connection
        finally:
            connection.close()

    def migrate(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        migration_dir = Path(__file__).parent / "migrations"
        migrations = sorted(migration_dir.glob("*.sql"))

        with self.connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
            applied = {
                row["version"]
                for row in connection.execute("SELECT version FROM schema_migrations")
            }
            for migration in migrations:
                if migration.name in applied:
                    continue
                connection.executescript(migration.read_text(encoding="utf-8"))
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (migration.name, _utc_now()),
                )
            connection.commit()

    def load_status(self) -> SystemStatus | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM system_runtime WHERE singleton_id = 1"
            ).fetchone()
        if row is None:
            return None
        return _status_from_row(row)

    def save_status(self, status: SystemStatus) -> None:
        values = (
            status.environment.value,
            status.state.value,
            status.execution_mode.value,
            status.boot_id,
            status.boot_count,
            status.started_at.isoformat(),
            status.updated_at.isoformat(),
            status.app_version,
            json.dumps(status.blockers, ensure_ascii=False),
        )
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO system_runtime(
                    singleton_id, environment, state, execution_mode, boot_id,
                    boot_count, started_at, updated_at, app_version, blockers_json
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(singleton_id) DO UPDATE SET
                    environment = excluded.environment,
                    state = excluded.state,
                    execution_mode = excluded.execution_mode,
                    boot_id = excluded.boot_id,
                    boot_count = excluded.boot_count,
                    started_at = excluded.started_at,
                    updated_at = excluded.updated_at,
                    app_version = excluded.app_version,
                    blockers_json = excluded.blockers_json
                """,
                values,
            )
            connection.commit()

    def append_audit_event(
        self,
        *,
        category: str,
        action: str,
        entity_type: str,
        entity_id: str,
        payload: dict[str, object],
        actor_type: str = "SYSTEM",
        actor_id: str = "local-core",
    ) -> AuditEvent:
        occurred_at = _utc_now()
        event_id = str(uuid4())
        payload_json = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

        with self.connect() as connection:
            previous = connection.execute(
                "SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            previous_hash = previous["event_hash"] if previous else "GENESIS"
            hash_input = "|".join(
                [
                    previous_hash,
                    event_id,
                    occurred_at,
                    category,
                    action,
                    entity_type,
                    entity_id,
                    actor_type,
                    actor_id,
                    payload_json,
                ]
            )
            event_hash = hashlib.sha256(hash_input.encode("utf-8")).hexdigest()
            cursor = connection.execute(
                """
                INSERT INTO audit_events(
                    event_id, occurred_at, category, action, entity_type,
                    entity_id, actor_type, actor_id, payload_json,
                    previous_hash, event_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    occurred_at,
                    category,
                    action,
                    entity_type,
                    entity_id,
                    actor_type,
                    actor_id,
                    payload_json,
                    previous_hash,
                    event_hash,
                ),
            )
            sequence = cursor.lastrowid
            connection.commit()

        return AuditEvent(
            sequence=sequence,
            event_id=event_id,
            occurred_at=datetime.fromisoformat(occurred_at),
            category=category,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_type=actor_type,
            actor_id=actor_id,
            payload=payload,
            previous_hash=previous_hash,
            event_hash=event_hash,
        )

    def save_market_batch(
        self,
        *,
        klines: list[ClosedKline],
        snapshot: MarketPriceSnapshot,
    ) -> None:
        stored_at = _utc_now()
        with self.connect() as connection:
            connection.executemany(
                """
                INSERT INTO closed_klines(
                    source, symbol, interval, open_time, close_time,
                    open_price, high_price, low_price, close_price,
                    volume, trade_count, stored_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, symbol, interval, open_time) DO UPDATE SET
                    close_time = excluded.close_time,
                    open_price = excluded.open_price,
                    high_price = excluded.high_price,
                    low_price = excluded.low_price,
                    close_price = excluded.close_price,
                    volume = excluded.volume,
                    trade_count = excluded.trade_count,
                    stored_at = excluded.stored_at
                """,
                [
                    (
                        item.source,
                        item.symbol,
                        item.interval,
                        item.open_time.isoformat(),
                        item.close_time.isoformat(),
                        str(item.open),
                        str(item.high),
                        str(item.low),
                        str(item.close),
                        str(item.volume),
                        item.trade_count,
                        stored_at,
                    )
                    for item in klines
                ],
            )
            connection.execute(
                """
                INSERT INTO market_price_snapshots(
                    source, symbol, observed_at, source_time, last_price,
                    mark_price, index_price, funding_rate, next_funding_at,
                    bid_price, ask_price, spread_pct
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, symbol, source_time) DO UPDATE SET
                    observed_at = excluded.observed_at,
                    last_price = excluded.last_price,
                    mark_price = excluded.mark_price,
                    index_price = excluded.index_price,
                    funding_rate = excluded.funding_rate,
                    next_funding_at = excluded.next_funding_at,
                    bid_price = excluded.bid_price,
                    ask_price = excluded.ask_price,
                    spread_pct = excluded.spread_pct
                """,
                (
                    snapshot.source,
                    snapshot.symbol,
                    snapshot.observed_at.isoformat(),
                    snapshot.source_time.isoformat(),
                    str(snapshot.last_price),
                    str(snapshot.mark_price),
                    str(snapshot.index_price),
                    str(snapshot.funding_rate),
                    snapshot.next_funding_at.isoformat(),
                    str(snapshot.bid_price),
                    str(snapshot.ask_price),
                    str(snapshot.spread_pct),
                ),
            )
            connection.commit()

    def load_market_connection_settings(self) -> MarketConnectionSettings | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM market_connection_settings WHERE singleton_id = 1"
            ).fetchone()
        if row is None:
            return None
        return MarketConnectionSettings(
            mode=MarketConnectionMode(row["mode"]),
            custom_proxy_url=row["custom_proxy_url"],
            gateway_url=row["gateway_url"],
            synthetic_fallback_enabled=bool(row["synthetic_fallback_enabled"]),
        )

    def save_market_connection_settings(self, settings: MarketConnectionSettings) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO market_connection_settings(
                    singleton_id, mode, custom_proxy_url, gateway_url,
                    synthetic_fallback_enabled, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(singleton_id) DO UPDATE SET
                    mode = excluded.mode,
                    custom_proxy_url = excluded.custom_proxy_url,
                    gateway_url = excluded.gateway_url,
                    synthetic_fallback_enabled = excluded.synthetic_fallback_enabled,
                    updated_at = excluded.updated_at
                """,
                (
                    settings.mode.value,
                    settings.custom_proxy_url,
                    settings.gateway_url,
                    int(settings.synthetic_fallback_enabled),
                    _utc_now(),
                ),
            )
            connection.commit()

    def load_latest_market_snapshot(self, symbol: str) -> MarketPriceSnapshot | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM market_price_snapshots
                WHERE symbol = ?
                ORDER BY sequence DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        if row is None:
            return None
        return MarketPriceSnapshot(
            source=row["source"],
            symbol=row["symbol"],
            observed_at=datetime.fromisoformat(row["observed_at"]),
            source_time=datetime.fromisoformat(row["source_time"]),
            last_price=row["last_price"],
            mark_price=row["mark_price"],
            index_price=row["index_price"],
            funding_rate=row["funding_rate"],
            next_funding_at=datetime.fromisoformat(row["next_funding_at"]),
            bid_price=row["bid_price"],
            ask_price=row["ask_price"],
            spread_pct=row["spread_pct"],
        )

    def get_kline_readiness(
        self,
        *,
        symbol: str,
        interval: str,
        required_count: int,
        source: str | None = None,
    ) -> KlineReadiness:
        source_clause = "AND source = ?" if source else ""
        parameters: tuple[object, ...] = (
            (symbol, interval, source) if source else (symbol, interval)
        )
        with self.connect() as connection:
            row = connection.execute(
                f"""
                SELECT COUNT(*) AS stored_count,
                       MAX(open_time) AS latest_open_time,
                       MAX(close_time) AS latest_close_time
                FROM closed_klines
                WHERE symbol = ? AND interval = ? {source_clause}
                """,
                parameters,
            ).fetchone()
        count = int(row["stored_count"])
        return KlineReadiness(
            interval=interval,
            stored_closed_count=count,
            required_count=required_count,
            warmed_up=count >= required_count,
            latest_open_time=(
                datetime.fromisoformat(row["latest_open_time"]) if row["latest_open_time"] else None
            ),
            latest_close_time=(
                datetime.fromisoformat(row["latest_close_time"])
                if row["latest_close_time"]
                else None
            ),
        )

    def load_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        source: str | None = None,
        limit: int = 1000,
    ) -> list[ClosedKline]:
        source_clause = "AND source = ?" if source else ""
        parameters: tuple[object, ...] = (
            (symbol, interval, source, limit) if source else (symbol, interval, limit)
        )
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM closed_klines
                WHERE symbol = ? AND interval = ? {source_clause}
                ORDER BY open_time DESC LIMIT ?
                """,
                parameters,
            ).fetchall()
        return [
            ClosedKline(
                source=row["source"],
                symbol=row["symbol"],
                interval=row["interval"],
                open_time=datetime.fromisoformat(row["open_time"]),
                close_time=datetime.fromisoformat(row["close_time"]),
                open=row["open_price"],
                high=row["high_price"],
                low=row["low_price"],
                close=row["close_price"],
                volume=row["volume"],
                trade_count=row["trade_count"],
            )
            for row in reversed(rows)
        ]

    def ensure_paper_accounts(self) -> None:
        now = datetime.now(UTC)
        for account_id in AccountId:
            if self.load_paper_account(account_id) is not None:
                continue
            self.save_paper_account(PaperAccount(account_id=account_id, updated_at=now))

    def save_paper_account(self, account: PaperAccount) -> None:
        payload = account.model_dump_json()
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO paper_accounts(account_id, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (account.account_id.value, payload, account.updated_at.isoformat()),
            )
            connection.commit()

    def load_paper_account(self, account_id: AccountId) -> PaperAccount | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM paper_accounts WHERE account_id = ?",
                (account_id.value,),
            ).fetchone()
        return PaperAccount.model_validate_json(row["payload_json"]) if row else None

    def list_paper_accounts(self) -> list[PaperAccount]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM paper_accounts ORDER BY account_id"
            ).fetchall()
        return [PaperAccount.model_validate_json(row["payload_json"]) for row in rows]

    def save_proposal(self, proposal: TradeProposal) -> None:
        now = _utc_now()
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO trade_proposals(
                    proposal_id, signal_id, status, expires_at, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(signal_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    proposal.proposal_id,
                    proposal.signal_id,
                    proposal.status.value,
                    proposal.expires_at.isoformat(),
                    proposal.model_dump_json(),
                    proposal.created_at.isoformat(),
                    now,
                ),
            )
            connection.commit()

    def load_latest_proposal(self) -> TradeProposal | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM trade_proposals ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        return TradeProposal.model_validate_json(row["payload_json"]) if row else None

    def save_position(self, position: PaperPosition) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO paper_positions(
                    position_id, account_id, status, payload_json, opened_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    position.position_id,
                    position.account_id.value,
                    position.status.value,
                    position.model_dump_json(),
                    position.opened_at.isoformat(),
                    position.updated_at.isoformat(),
                ),
            )
            connection.commit()

    def list_positions(
        self, status: PositionStatus | None = PositionStatus.OPEN
    ) -> list[PaperPosition]:
        query = "SELECT payload_json FROM paper_positions"
        parameters: tuple[object, ...] = ()
        if status is not None:
            query += " WHERE status = ?"
            parameters = (status.value,)
        query += " ORDER BY opened_at DESC"
        with self.connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [PaperPosition.model_validate_json(row["payload_json"]) for row in rows]

    def save_trade(self, trade: PaperTrade) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO paper_trades(
                    trade_id, account_id, payload_json, closed_at
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    trade.trade_id,
                    trade.account_id.value,
                    trade.model_dump_json(),
                    trade.closed_at.isoformat(),
                ),
            )
            connection.commit()

    def list_trades(self, limit: int = 1000) -> list[PaperTrade]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM paper_trades ORDER BY closed_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [PaperTrade.model_validate_json(row["payload_json"]) for row in rows]

    def save_manual_order(self, order: ManualPaperOrder) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO manual_paper_orders(
                    order_id, status, source, symbol, created_at, updated_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (
                    order.order_id,
                    order.status.value,
                    order.source,
                    order.symbol,
                    order.created_at.isoformat(),
                    order.updated_at.isoformat(),
                    order.model_dump_json(),
                ),
            )
            connection.commit()

    def load_manual_order(self, order_id: str) -> ManualPaperOrder | None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM manual_paper_orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()
        return ManualPaperOrder.model_validate_json(row["payload_json"]) if row else None

    def list_manual_orders(
        self,
        *,
        status: ManualOrderStatus | None = None,
        limit: int = 100,
    ) -> list[ManualPaperOrder]:
        query = "SELECT payload_json FROM manual_paper_orders"
        parameters: tuple[object, ...]
        if status is None:
            parameters = (limit,)
        else:
            query += " WHERE status = ?"
            parameters = (status.value, limit)
        query += " ORDER BY created_at DESC LIMIT ?"
        with self.connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [ManualPaperOrder.model_validate_json(row["payload_json"]) for row in rows]

    def save_manual_position(self, position: ManualPaperPosition) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO manual_paper_positions(
                    position_id, status, source, symbol, opened_at, updated_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_id) DO UPDATE SET
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (
                    position.position_id,
                    position.status.value,
                    position.source,
                    position.symbol,
                    position.opened_at.isoformat(),
                    position.updated_at.isoformat(),
                    position.model_dump_json(),
                ),
            )
            connection.commit()

    def load_open_manual_position(self) -> ManualPaperPosition | None:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM manual_paper_positions
                WHERE status = ? ORDER BY opened_at DESC LIMIT 1
                """,
                (ManualPositionStatus.OPEN.value,),
            ).fetchone()
        return ManualPaperPosition.model_validate_json(row["payload_json"]) if row else None

    def append_ledger(
        self,
        *,
        account_id: AccountId,
        entry_type: str,
        amount: str,
        balance_after: str,
        reference_id: str,
        payload: dict[str, object] | None = None,
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO paper_ledger(
                    account_id, occurred_at, entry_type, amount,
                    balance_after, reference_id, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    account_id.value,
                    _utc_now(),
                    entry_type,
                    amount,
                    balance_after,
                    reference_id,
                    json.dumps(payload or {}, ensure_ascii=False, sort_keys=True),
                ),
            )
            connection.commit()

    def save_information_item(self, item: InformationItem) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO information_events(
                    event_id, source, published_at, first_observed_at, payload_json
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET payload_json = excluded.payload_json
                """,
                (
                    item.event_id,
                    item.source,
                    item.published_at.isoformat(),
                    item.first_observed_at.isoformat(),
                    item.model_dump_json(),
                ),
            )
            connection.commit()

    def list_information_items(self, limit: int = 50) -> list[InformationItem]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM information_events ORDER BY published_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [InformationItem.model_validate_json(row["payload_json"]) for row in rows]

    def save_backtest_report(self, report: BacktestReport) -> None:
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO backtest_runs(run_id, created_at, payload_json) VALUES (?, ?, ?)",
                (report.run_id, report.finished_at.isoformat(), report.model_dump_json()),
            )
            connection.commit()

    def list_audit_events(self, limit: int = 50) -> list[AuditEvent]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM audit_events ORDER BY sequence DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_audit_from_row(row) for row in rows]

    def verify_audit_chain(self) -> bool:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM audit_events ORDER BY sequence ASC").fetchall()

        previous_hash = "GENESIS"
        for row in rows:
            if row["previous_hash"] != previous_hash:
                return False
            hash_input = "|".join(
                [
                    previous_hash,
                    row["event_id"],
                    row["occurred_at"],
                    row["category"],
                    row["action"],
                    row["entity_type"],
                    row["entity_id"],
                    row["actor_type"],
                    row["actor_id"],
                    row["payload_json"],
                ]
            )
            if hashlib.sha256(hash_input.encode("utf-8")).hexdigest() != row["event_hash"]:
                return False
            previous_hash = row["event_hash"]
        return True

    def ping(self) -> bool:
        with self.connect() as connection:
            return connection.execute("SELECT 1").fetchone()[0] == 1


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _status_from_row(row: sqlite3.Row) -> SystemStatus:
    blockers = tuple(json.loads(row["blockers_json"]))
    market_data_ready = SystemState(row["state"]) == SystemState.READY and not any(
        blocker.startswith("REALTIME_MARKET_DATA_") for blocker in blockers
    )
    return SystemStatus(
        environment=RuntimeEnvironment(row["environment"]),
        state=SystemState(row["state"]),
        execution_mode=ExecutionMode(row["execution_mode"]),
        boot_id=row["boot_id"],
        boot_count=row["boot_count"],
        started_at=datetime.fromisoformat(row["started_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        app_version=row["app_version"],
        blockers=blockers,
        capabilities=CapabilityStatus(realtime_market_data=market_data_ready),
    )


def _audit_from_row(row: sqlite3.Row) -> AuditEvent:
    return AuditEvent(
        sequence=row["sequence"],
        event_id=row["event_id"],
        occurred_at=datetime.fromisoformat(row["occurred_at"]),
        category=row["category"],
        action=row["action"],
        entity_type=row["entity_type"],
        entity_id=row["entity_id"],
        actor_type=row["actor_type"],
        actor_id=row["actor_id"],
        payload=json.loads(row["payload_json"]),
        previous_hash=row["previous_hash"],
        event_hash=row["event_hash"],
    )
