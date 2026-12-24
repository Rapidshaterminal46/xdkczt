# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request, status

from app.domain.models import ClosedKline, MarketPriceSnapshot
from app.services.binance_public import BinancePublicClient
from app.services.market_provider import PublicMarketProvider
from app.services.okx_public import OkxPublicClient


def _provider_from_environment() -> PublicMarketProvider:
    name = os.getenv("MARKET_GATEWAY_PROVIDER", "BINANCE").upper()
    if name == "BINANCE":
        return BinancePublicClient("https://fapi.binance.com")
    if name == "OKX":
        return OkxPublicClient("https://www.okx.com")
    raise ValueError("MARKET_GATEWAY_PROVIDER must be BINANCE or OKX")


@asynccontextmanager
async def lifespan(app: FastAPI):
    provider = _provider_from_environment()
    app.state.provider = provider
    try:
        yield
    finally:
        provider.close()


gateway_app = FastAPI(
    title="SOL Read-only Market Gateway",
    description="Normalized public market data only; no account or order endpoints",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


@gateway_app.get("/healthz")
def health(request: Request) -> dict[str, str]:
    provider: PublicMarketProvider = request.app.state.provider
    return {"status": "ok", "source": provider.source_name}


@gateway_app.get("/v1/time")
def server_time(request: Request) -> dict[str, str]:
    provider: PublicMarketProvider = request.app.state.provider
    try:
        current = provider.fetch_server_time()
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return {"source": provider.source_name, "server_time": current.isoformat()}


@gateway_app.get("/v1/klines", response_model=list[ClosedKline])
def klines(
    request: Request,
    symbol: str = Query(pattern="^SOLUSDT$"),
    interval: str = Query(pattern="^(1h|4h)$"),
    limit: int = Query(ge=20, le=500),
) -> list[ClosedKline]:
    provider: PublicMarketProvider = request.app.state.provider
    try:
        current = provider.fetch_server_time()
        return provider.fetch_closed_klines(
            symbol=symbol,
            interval=interval,
            limit=limit,
            server_time=current,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@gateway_app.get("/v1/snapshot", response_model=MarketPriceSnapshot)
def snapshot(
    request: Request,
    symbol: str = Query(pattern="^SOLUSDT$"),
) -> MarketPriceSnapshot:
    provider: PublicMarketProvider = request.app.state.provider
    try:
        return provider.fetch_price_snapshot(symbol=symbol)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
