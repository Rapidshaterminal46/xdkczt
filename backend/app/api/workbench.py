# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, status

from app.domain.trading import (
    ApprovalRequest,
    BacktestReport,
    BacktestRequest,
    ManualCapitalRequest,
    ManualOrderPriceUpdate,
    ManualOrderRequest,
    ManualPaperOrder,
    ManualPaperPosition,
    ManualProtectionUpdate,
    ManualTerminalSnapshot,
    TradeProposal,
    WorkbenchSnapshot,
)
from app.services.manual_paper import ManualPaperError
from app.services.paper_broker import PaperBrokerError

router = APIRouter(prefix="/api/v1", tags=["paper-trading"])


@router.get("/workbench", response_model=WorkbenchSnapshot)
def workbench(request: Request) -> WorkbenchSnapshot:
    return request.app.state.workbench.snapshot()


@router.post("/proposals/{proposal_id}/decision", response_model=TradeProposal)
def decide_proposal(
    proposal_id: str,
    payload: ApprovalRequest,
    request: Request,
) -> TradeProposal:
    try:
        return request.app.state.workbench.decide_proposal(proposal_id, payload)
    except PaperBrokerError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/backtests", response_model=BacktestReport)
def run_backtest(payload: BacktestRequest, request: Request) -> BacktestReport:
    return request.app.state.workbench.run_backtest(payload)


@router.get("/paper/manual", response_model=ManualTerminalSnapshot)
def manual_terminal(request: Request) -> ManualTerminalSnapshot:
    return request.app.state.workbench.manual.snapshot()


@router.put("/paper/manual/capital", response_model=ManualTerminalSnapshot)
def set_manual_capital(
    payload: ManualCapitalRequest,
    request: Request,
) -> ManualTerminalSnapshot:
    try:
        return request.app.state.workbench.manual.set_capital(payload.equity)
    except ManualPaperError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/paper/manual/orders", response_model=ManualPaperOrder)
def submit_manual_order(
    payload: ManualOrderRequest,
    request: Request,
) -> ManualPaperOrder:
    try:
        return request.app.state.workbench.manual.submit_order(payload)
    except ManualPaperError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/paper/manual/orders/{order_id}/price", response_model=ManualPaperOrder)
def move_manual_order(
    order_id: str,
    payload: ManualOrderPriceUpdate,
    request: Request,
) -> ManualPaperOrder:
    try:
        return request.app.state.workbench.manual.move_order(order_id, payload)
    except ManualPaperError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.delete("/paper/manual/orders/{order_id}", response_model=ManualPaperOrder)
def cancel_manual_order(order_id: str, request: Request) -> ManualPaperOrder:
    try:
        return request.app.state.workbench.manual.cancel_order(order_id)
    except ManualPaperError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/paper/manual/position/protection", response_model=ManualPaperPosition)
def update_manual_protection(
    payload: ManualProtectionUpdate,
    request: Request,
) -> ManualPaperPosition:
    try:
        return request.app.state.workbench.manual.update_protection(payload)
    except ManualPaperError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/paper/manual/position/close", response_model=ManualPaperPosition)
def close_manual_position(request: Request) -> ManualPaperPosition:
    try:
        return request.app.state.workbench.manual.close_position()
    except ManualPaperError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
