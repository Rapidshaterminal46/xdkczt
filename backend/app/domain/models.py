from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.config import RuntimeEnvironment


class SystemState(StrEnum):
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RECONCILING = "RECONCILING"
    READY = "READY"
    DEGRADED = "DEGRADED"
    HALTED = "HALTED"
    STOPPING = "STOPPING"


class ExecutionMode(StrEnum):
    DISABLED = "DISABLED"


class CapabilityStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    local_persistence: bool = True
    audit_chain: bool = True
    realtime_market_data: bool = False
    paper_broker: bool = True
    ai_analysis: bool = True
    mobile_remote_access: bool = False
    exchange_account_access: bool = False
    exchange_order_submission: bool = False


class MarketDataState(StrEnum):
    DISABLED = "DISABLED"
    SYNCING = "SYNCING"
    READY = "READY"
    DEGRADED = "DEGRADED"


class MarketFeedKind(StrEnum):
    REAL = "REAL"
    REPLAY = "REPLAY"
    SYNTHETIC = "SYNTHETIC"
    CACHED = "CACHED"
    UNAVAILABLE = "UNAVAILABLE"


class MarketConnectionMode(StrEnum):
    DIRECT = "DIRECT"
    SYSTEM_PROXY = "SYSTEM_PROXY"
    CUSTOM_PROXY = "CUSTOM_PROXY"
    REMOTE_GATEWAY = "REMOTE_GATEWAY"


class MarketConnectionSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode: MarketConnectionMode = MarketConnectionMode.DIRECT
    custom_proxy_url: str | None = None
    gateway_url: str | None = None
    synthetic_fallback_enabled: bool = True

    @field_validator("custom_proxy_url")
    @classmethod
    def validate_proxy_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        from urllib.parse import urlparse

        parsed = urlparse(value.strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Proxy must be an HTTP(S) URL without embedded credentials")
        return value.strip().rstrip("/")

    @field_validator("gateway_url")
    @classmethod
    def validate_gateway_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        from urllib.parse import urlparse

        parsed = urlparse(value.strip())
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Gateway must be an HTTPS URL without embedded credentials")
        return value.strip().rstrip("/")

    @model_validator(mode="after")
    def require_mode_value(self) -> MarketConnectionSettings:
        if self.mode is MarketConnectionMode.CUSTOM_PROXY and not self.custom_proxy_url:
            raise ValueError("CUSTOM_PROXY requires custom_proxy_url")
        if self.mode is MarketConnectionMode.REMOTE_GATEWAY and not self.gateway_url:
            raise ValueError("REMOTE_GATEWAY requires gateway_url")
        return self


class MarketConnectionStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    settings: MarketConnectionSettings
    effective_route: str
    system_proxy_detected: bool = False
    restart_required: bool = False


class MarketConnectionProbe(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: str
    label: str
    success: bool
    latency_ms: int | None = None
    server_time: datetime | None = None
    error: str | None = None


class MarketConnectionDiagnostics(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: MarketConnectionStatus
    tested_at: datetime
    results: tuple[MarketConnectionProbe, ...]


class ClosedKline(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: str = "BINANCE_USDM"
    symbol: str
    interval: str
    open_time: datetime
    close_time: datetime
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: Decimal = Field(ge=0)
    trade_count: int = Field(ge=0)


class MarketPriceSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: str = "BINANCE_USDM"
    symbol: str
    observed_at: datetime
    source_time: datetime
    last_price: Decimal = Field(gt=0)
    mark_price: Decimal = Field(gt=0)
    index_price: Decimal = Field(gt=0)
    funding_rate: Decimal
    next_funding_at: datetime
    bid_price: Decimal = Field(gt=0)
    ask_price: Decimal = Field(gt=0)
    spread_pct: Decimal = Field(ge=0)


class MicrostructureState(StrEnum):
    READY = "READY"
    UNAVAILABLE = "UNAVAILABLE"
    UNSUPPORTED = "UNSUPPORTED"


class OrderBookLevel(BaseModel):
    model_config = ConfigDict(frozen=True)

    price: Decimal = Field(gt=0)
    quantity: Decimal = Field(ge=0)
    order_count: int | None = Field(default=None, ge=0)


class PublicTrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    trade_id: str
    price: Decimal = Field(gt=0)
    quantity: Decimal = Field(gt=0)
    taker_side: str
    traded_at: datetime

    @field_validator("taker_side")
    @classmethod
    def validate_taker_side(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"BUY", "SELL"}:
            raise ValueError("taker_side must be BUY or SELL")
        return normalized


class MarketMicrostructure(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str = "SOLUSDT"
    source: str = "UNAVAILABLE"
    source_label: str = "微观行情不可用"
    state: MicrostructureState = MicrostructureState.UNAVAILABLE
    is_live: bool = False
    refreshed_at: datetime
    source_time: datetime | None = None
    sequence_id: int | None = None
    quantity_unit: str = "SOL"
    bids: tuple[OrderBookLevel, ...] = ()
    asks: tuple[OrderBookLevel, ...] = ()
    recent_trades: tuple[PublicTrade, ...] = ()
    error: str | None = None

    @field_validator("quantity_unit")
    @classmethod
    def validate_quantity_unit(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {"SOL", "CONTRACTS"}:
            raise ValueError("quantity_unit must be SOL or CONTRACTS")
        return normalized


class KlineReadiness(BaseModel):
    model_config = ConfigDict(frozen=True)

    interval: str
    stored_closed_count: int = Field(ge=0)
    required_count: int = Field(ge=1)
    warmed_up: bool
    latest_open_time: datetime | None = None
    latest_close_time: datetime | None = None


class MarketOverview(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    state: MarketDataState
    signals_allowed: bool
    source_label: str = "等待行情"
    data_mode: str = "UNAVAILABLE"
    feed_kind: MarketFeedKind = MarketFeedKind.UNAVAILABLE
    is_live: bool = False
    evaluation_eligible: bool = False
    refreshed_at: datetime | None = None
    refresh_duration_ms: int | None = None
    last_error: str | None = None
    provider_failures: tuple[str, ...] = ()
    quality_issues: tuple[str, ...] = ()
    price: MarketPriceSnapshot | None = None
    klines: tuple[KlineReadiness, ...] = ()


class SystemStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    environment: RuntimeEnvironment
    state: SystemState
    execution_mode: ExecutionMode = ExecutionMode.DISABLED
    boot_id: str
    boot_count: int = Field(ge=1)
    started_at: datetime
    updated_at: datetime
    app_version: str
    blockers: tuple[str, ...] = ()
    capabilities: CapabilityStatus = CapabilityStatus()


class AuditEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    sequence: int
    event_id: str
    occurred_at: datetime
    category: str
    action: str
    entity_type: str
    entity_id: str
    actor_type: str
    actor_id: str
    payload: dict[str, object]
    previous_hash: str
    event_hash: str


class HealthStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: str = "ok"
    database: str
    audit_chain: str
    environment: RuntimeEnvironment
    state: SystemState
