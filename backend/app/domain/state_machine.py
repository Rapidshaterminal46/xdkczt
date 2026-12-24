# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from app.domain.models import SystemState


class InvalidStateTransition(ValueError):
    pass


ALLOWED_TRANSITIONS: dict[SystemState, frozenset[SystemState]] = {
    SystemState.STOPPED: frozenset({SystemState.STARTING}),
    SystemState.STARTING: frozenset(
        {SystemState.RECONCILING, SystemState.HALTED, SystemState.STOPPING}
    ),
    SystemState.RECONCILING: frozenset(
        {
            SystemState.READY,
            SystemState.DEGRADED,
            SystemState.HALTED,
            SystemState.STOPPING,
        }
    ),
    SystemState.READY: frozenset({SystemState.DEGRADED, SystemState.HALTED, SystemState.STOPPING}),
    SystemState.DEGRADED: frozenset(
        {
            SystemState.RECONCILING,
            SystemState.READY,
            SystemState.HALTED,
            SystemState.STOPPING,
        }
    ),
    SystemState.HALTED: frozenset({SystemState.RECONCILING, SystemState.STOPPING}),
    SystemState.STOPPING: frozenset({SystemState.STOPPED}),
}


def ensure_transition(current: SystemState, target: SystemState) -> None:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStateTransition(f"Invalid system transition: {current} -> {target}")
