# free signals: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.domain.models import (
    ClosedKline,
    MarketConnectionDiagnostics,
    MarketConnectionSettings,
    MarketConnectionStatus,
    MarketMicrostructure,
    MarketOverview,
)

router = APIRouter(prefix="/api/v1/market", tags=["public-market-data"])


@router.get("/overview", response_model=MarketOverview)
def market_overview(request: Request) -> MarketOverview:
    return request.app.state.market_data.get_overview()


@router.get("/microstructure", response_model=MarketMicrostructure)
def market_microstructure(request: Request) -> MarketMicrostructure:
    return request.app.state.market_data.get_microstructure()


@router.post("/refresh", response_model=MarketOverview)
def refresh_market(request: Request) -> MarketOverview:
    return request.app.state.market_data.refresh_once()


@router.get("/connection", response_model=MarketConnectionStatus)
def market_connection(request: Request) -> MarketConnectionStatus:
    settings = request.app.state.database.load_market_connection_settings()
    if settings is None:
        settings = request.app.state.market_connections.initialize()
    return request.app.state.market_connections.get_status(settings)


@router.put("/connection", response_model=MarketConnectionStatus)
def update_market_connection(
    request: Request,
    settings: MarketConnectionSettings,
) -> MarketConnectionStatus:
    service = request.app.state.market_connections
    provider = service.build_provider(settings)
    service.save(settings)
    request.app.state.market_data.replace_client(provider)
    return service.get_status(settings)


@router.post("/connection/test", response_model=MarketConnectionDiagnostics)
def test_market_connection(
    request: Request,
    settings: MarketConnectionSettings,
) -> MarketConnectionDiagnostics:
    return request.app.state.market_connections.diagnose(settings)


@router.get("/klines", response_model=list[ClosedKline])
def market_klines(
    request: Request,
    interval: str = Query(default="1h", pattern="^(1m|1h|4h)$"),
    limit: int = Query(default=80, ge=20, le=500),
) -> list[ClosedKline]:
    overview = request.app.state.market_data.get_overview()
    source = overview.price.source if overview.price else None
    if source is None:
        return []
    return request.app.state.database.load_closed_klines(
        symbol="SOLUSDT",
        interval=interval,
        source=source,
        limit=limit,
    )
