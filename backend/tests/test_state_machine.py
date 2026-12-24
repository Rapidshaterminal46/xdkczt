import pytest
from app.config import AppConfig
from app.domain.models import SystemState
from app.domain.state_machine import InvalidStateTransition, ensure_transition
from app.persistence.database import Database
from app.services.runtime import RuntimeService


def test_valid_startup_transition() -> None:
    ensure_transition(SystemState.STARTING, SystemState.RECONCILING)


def test_ready_cannot_jump_to_stopped() -> None:
    with pytest.raises(InvalidStateTransition):
        ensure_transition(SystemState.READY, SystemState.STOPPED)


def test_market_health_cannot_revive_halted_runtime(tmp_path) -> None:
    config = AppConfig(database_path=tmp_path / "runtime.db", market_data_enabled=False)
    runtime = RuntimeService(config, Database(config.database_path))
    runtime.start()
    runtime.transition(SystemState.HALTED, reason="TEST_SAFETY_HALT")

    runtime.set_market_data_health(ready=True, reason="LATE_MARKET_REFRESH")

    status = runtime.require_status()
    assert status.state == SystemState.HALTED
    assert status.capabilities.realtime_market_data is False
