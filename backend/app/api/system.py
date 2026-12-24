# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.domain.models import AuditEvent, HealthStatus, SystemStatus

router = APIRouter()


@router.get("/healthz", response_model=HealthStatus)
def health(request: Request) -> HealthStatus:
    database = request.app.state.database
    runtime = request.app.state.runtime
    status = runtime.require_status()
    return HealthStatus(
        database="ok" if database.ping() else "failed",
        audit_chain="ok" if database.verify_audit_chain() else "failed",
        environment=status.environment,
        state=status.state,
    )


@router.get("/api/v1/system/status", response_model=SystemStatus)
def system_status(request: Request) -> SystemStatus:
    return request.app.state.runtime.require_status()


@router.get("/api/v1/system/audit", response_model=list[AuditEvent])
def audit_events(
    request: Request,
    limit: int = Query(default=25, ge=1, le=200),
) -> list[AuditEvent]:
    return request.app.state.database.list_audit_events(limit=limit)
