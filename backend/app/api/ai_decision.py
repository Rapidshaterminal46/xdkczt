# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from app.domain.trading import AiDecisionReport, AiDecisionSnapshot
from app.services.ai_decision import AiDecisionError

router = APIRouter(prefix="/api/v1/ai/decision", tags=["ai-decision"])


@router.get("", response_model=AiDecisionSnapshot)
def decision_snapshot(request: Request) -> AiDecisionSnapshot:
    return request.app.state.ai_decision.snapshot()


@router.post("/runs", response_model=AiDecisionSnapshot, status_code=status.HTTP_202_ACCEPTED)
def start_decision(request: Request) -> AiDecisionSnapshot:
    try:
        return request.app.state.ai_decision.start()
    except AiDecisionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/runs/stop", response_model=AiDecisionSnapshot)
def stop_decision(request: Request) -> AiDecisionSnapshot:
    try:
        return request.app.state.ai_decision.stop()
    except AiDecisionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/reports/{run_id}", response_model=AiDecisionReport)
def decision_report(run_id: str, request: Request) -> AiDecisionReport:
    try:
        return request.app.state.ai_decision.report(run_id)
    except AiDecisionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
