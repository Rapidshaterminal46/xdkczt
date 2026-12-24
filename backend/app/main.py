# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.ai_decision import router as ai_decision_router
from app.api.market import router as market_router
from app.api.system import router as system_router
from app.api.workbench import router as workbench_router
from app.config import AppConfig
from app.persistence.database import Database
from app.services.ai_decision import AiDecisionService
from app.services.information import InformationService
from app.services.market_connection import MarketConnectionService
from app.services.market_data import MarketDataService
from app.services.runtime import RuntimeService
from app.services.workbench import WorkbenchService

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = PROJECT_ROOT / "data" / "frontend-build"


def create_app(config: AppConfig | None = None) -> FastAPI:
    app_config = config or AppConfig.from_environment()
    database = Database(app_config.database_path)
    database.migrate()
    runtime = RuntimeService(app_config, database)
    information = InformationService(database)
    ai_decision = AiDecisionService(PROJECT_ROOT / "TradingAgents")
    workbench = WorkbenchService(database, information)
    market_connections = MarketConnectionService(database, app_config)
    connection_settings = market_connections.initialize()
    market_provider = market_connections.build_provider(connection_settings)
    market_data = MarketDataService(
        database=database,
        client=market_provider,
        observer=runtime,
        enabled=app_config.market_data_enabled,
        poll_seconds=app_config.market_data_poll_seconds,
    )
    market_data.set_refresh_handler(workbench.on_market_refresh)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.config = app_config
        app.state.database = database
        app.state.runtime = runtime
        app.state.market_data = market_data
        app.state.market_connections = market_connections
        app.state.workbench = workbench
        app.state.ai_decision = ai_decision
        runtime.start()
        workbench.initialize()
        market_data.start()
        try:
            yield
        finally:
            ai_decision.close()
            market_data.stop()
            runtime.stop()

    app = FastAPI(
        title="SOL Paper Trader",
        version=app_config.app_version,
        description="PAPER_LOCAL trading lab with no exchange order capability",
        lifespan=lifespan,
    )
    app.include_router(system_router)
    app.include_router(ai_decision_router)
    app.include_router(market_router)
    app.include_router(workbench_router)

    if (FRONTEND_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    if (FRONTEND_DIST / "index.html").exists():

        @app.get("/{path:path}", include_in_schema=False)
        def frontend(path: str) -> FileResponse:
            requested = (FRONTEND_DIST / path).resolve()
            if path and requested.is_relative_to(FRONTEND_DIST) and requested.is_file():
                return FileResponse(requested)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


app = create_app()
