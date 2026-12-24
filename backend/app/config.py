# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

import os
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RuntimeEnvironment(StrEnum):
    PAPER_LOCAL = "PAPER_LOCAL"


class AppConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    environment: RuntimeEnvironment = RuntimeEnvironment.PAPER_LOCAL
    database_path: Path = Path("data/runtime/paper_local.db")
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    app_version: str = "1.0.0"
    market_data_enabled: bool = True
    market_data_poll_seconds: int = Field(default=60, ge=15, le=3600)
    market_data_mode: str = "AUTO"
    synthetic_fallback_enabled: bool = True
    remote_gateway_url: str | None = None
    replay_file: Path = Path("data/replay/solusdt.json")
    binance_public_base_url: str = "https://fapi.binance.com"
    okx_public_base_url: str = "https://www.okx.com"

    @field_validator("host")
    @classmethod
    def require_loopback_host(cls, value: str) -> str:
        if value not in {"127.0.0.1", "localhost"}:
            raise ValueError("The safety skeleton may only bind to the loopback interface")
        return value

    @field_validator("binance_public_base_url")
    @classmethod
    def require_official_binance_public_endpoint(cls, value: str) -> str:
        if value.rstrip("/") != "https://fapi.binance.com":
            raise ValueError("Only the official Binance USD-M public market endpoint is allowed")
        return value.rstrip("/")

    @field_validator("market_data_mode")
    @classmethod
    def require_supported_market_mode(cls, value: str) -> str:
        normalized = value.upper()
        if normalized not in {
            "AUTO",
            "BINANCE",
            "OKX",
            "GATEWAY",
            "REPLAY",
            "SYNTHETIC",
        }:
            raise ValueError(
                "Market data mode must be AUTO, BINANCE, OKX, GATEWAY, REPLAY, or SYNTHETIC"
            )
        return normalized

    @field_validator("remote_gateway_url")
    @classmethod
    def require_secure_gateway(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Remote market gateway must be an HTTPS URL without credentials")
        return value.rstrip("/")

    @field_validator("okx_public_base_url")
    @classmethod
    def require_official_okx_public_endpoint(cls, value: str) -> str:
        if value.rstrip("/") != "https://www.okx.com":
            raise ValueError("Only the official OKX public endpoint is allowed")
        return value.rstrip("/")

    @classmethod
    def from_environment(cls) -> AppConfig:
        environment = os.getenv("TRADING_APP_ENV", RuntimeEnvironment.PAPER_LOCAL.value)
        if environment != RuntimeEnvironment.PAPER_LOCAL.value:
            raise ValueError("Only PAPER_LOCAL is available in the safety skeleton")

        return cls(
            environment=RuntimeEnvironment(environment),
            database_path=Path(os.getenv("TRADING_APP_DATABASE", "data/runtime/paper_local.db")),
            host=os.getenv("TRADING_APP_HOST", "127.0.0.1"),
            port=int(os.getenv("TRADING_APP_PORT", "8765")),
            market_data_enabled=os.getenv("TRADING_MARKET_DATA_ENABLED", "true").lower()
            not in {"0", "false", "no"},
            market_data_poll_seconds=int(os.getenv("TRADING_MARKET_POLL_SECONDS", "60")),
            market_data_mode=os.getenv("TRADING_MARKET_DATA_MODE", "AUTO"),
            synthetic_fallback_enabled=os.getenv(
                "TRADING_SYNTHETIC_FALLBACK_ENABLED", "true"
            ).lower()
            not in {"0", "false", "no"},
            remote_gateway_url=os.getenv("TRADING_REMOTE_GATEWAY_URL") or None,
            replay_file=Path(os.getenv("TRADING_REPLAY_FILE", "data/replay/solusdt.json")),
        )
