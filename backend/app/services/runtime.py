# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime
from threading import RLock
from uuid import uuid4

from app.config import AppConfig
from app.domain.models import ExecutionMode, SystemState, SystemStatus
from app.domain.state_machine import ensure_transition
from app.persistence.database import Database

SKELETON_BLOCKERS = ("REALTIME_MARKET_DATA_SYNC_PENDING",)
MARKET_DATA_BLOCKERS = {
    "REALTIME_MARKET_DATA_SYNC_PENDING",
    "REALTIME_MARKET_DATA_UNAVAILABLE",
}


class RuntimeService:
    def __init__(self, config: AppConfig, database: Database) -> None:
        self.config = config
        self.database = database
        self._lock = RLock()

    def start(self) -> SystemStatus:
        with self._lock:
            self.database.migrate()
            previous = self.database.load_status()
            now = datetime.now(UTC)
            boot_count = (previous.boot_count if previous else 0) + 1
            boot_id = str(uuid4())
            previous_state = previous.state if previous else SystemState.STOPPED
            start_reason = (
                "APPLICATION_START"
                if previous_state == SystemState.STOPPED
                else "RECOVERING_UNCLEAN_SHUTDOWN"
            )

            starting = SystemStatus(
                environment=self.config.environment,
                state=SystemState.STARTING,
                execution_mode=ExecutionMode.DISABLED,
                boot_id=boot_id,
                boot_count=boot_count,
                started_at=now,
                updated_at=now,
                app_version=self.config.app_version,
                blockers=SKELETON_BLOCKERS,
            )
            self.database.save_status(starting)
            self._audit_transition(previous_state, starting, reason=start_reason)

            self.transition(SystemState.RECONCILING, reason="LOCAL_DATABASE_CHECK")
            if not self.database.ping() or not self.database.verify_audit_chain():
                return self.transition(SystemState.HALTED, reason="LOCAL_INTEGRITY_CHECK_FAILED")

            return self.transition(
                SystemState.DEGRADED,
                reason="SAFETY_SKELETON_ONLY",
                blockers=SKELETON_BLOCKERS,
            )

    def stop(self) -> None:
        with self._lock:
            current = self.database.load_status()
            if current is None or current.state == SystemState.STOPPED:
                return
            if current.state != SystemState.STOPPING:
                self.transition(SystemState.STOPPING, reason="APPLICATION_SHUTDOWN")
            self.transition(SystemState.STOPPED, reason="APPLICATION_STOPPED")

    def transition(
        self,
        target: SystemState,
        *,
        reason: str,
        blockers: tuple[str, ...] | None = None,
    ) -> SystemStatus:
        with self._lock:
            current = self.require_status()
            ensure_transition(current.state, target)
            updated = current.model_copy(
                update={
                    "state": target,
                    "updated_at": datetime.now(UTC),
                    "blockers": current.blockers if blockers is None else blockers,
                }
            )
            self.database.save_status(updated)
            self._audit_transition(current.state, updated, reason=reason)
            return updated

    def require_status(self) -> SystemStatus:
        status = self.database.load_status()
        if status is None:
            raise RuntimeError("Runtime status is not initialized")
        return status

    def set_market_data_health(self, *, ready: bool, reason: str) -> None:
        with self._lock:
            current = self.require_status()
            blockers = [item for item in current.blockers if item not in MARKET_DATA_BLOCKERS]
            if not ready:
                blockers.append("REALTIME_MARKET_DATA_UNAVAILABLE")
            updated_blockers = tuple(blockers)
            terminal_states = {
                SystemState.HALTED,
                SystemState.STOPPING,
                SystemState.STOPPED,
            }
            next_state = (
                current.state
                if current.state in terminal_states
                else SystemState.READY
                if ready and not updated_blockers
                else SystemState.DEGRADED
            )
            realtime_ready = ready and current.state not in terminal_states
            if (
                updated_blockers == current.blockers
                and next_state == current.state
                and current.capabilities.realtime_market_data == realtime_ready
            ):
                return
            updated = current.model_copy(
                update={
                    "state": next_state,
                    "updated_at": datetime.now(UTC),
                    "blockers": updated_blockers,
                    "capabilities": current.capabilities.model_copy(
                        update={"realtime_market_data": realtime_ready}
                    ),
                }
            )
            self.database.save_status(updated)
            self.database.append_audit_event(
                category="MARKET_DATA",
                action="HEALTH_CHANGED",
                entity_type="PUBLIC_MARKET_FEED",
                entity_id="BINANCE_USDM:SOLUSDT",
                payload={
                    "ready": ready,
                    "reason": reason,
                    "execution_mode": current.execution_mode.value,
                },
            )

    def _audit_transition(
        self,
        previous: SystemState,
        current: SystemStatus,
        *,
        reason: str = "APPLICATION_START",
    ) -> None:
        self.database.append_audit_event(
            category="SYSTEM",
            action="STATE_TRANSITION",
            entity_type="SYSTEM_RUNTIME",
            entity_id="singleton",
            payload={
                "from": previous.value,
                "to": current.state.value,
                "reason": reason,
                "boot_id": current.boot_id,
                "boot_count": current.boot_count,
                "environment": current.environment.value,
                "execution_mode": current.execution_mode.value,
            },
        )
