# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime
from time import perf_counter
from urllib.request import getproxies

from app.config import AppConfig
from app.domain.models import (
    MarketConnectionDiagnostics,
    MarketConnectionMode,
    MarketConnectionProbe,
    MarketConnectionSettings,
    MarketConnectionStatus,
)
from app.persistence.database import Database
from app.services.binance_public import BinancePublicClient
from app.services.market_provider import FallbackMarketProvider, PublicMarketProvider
from app.services.okx_public import OkxPublicClient
from app.services.remote_gateway import RemoteGatewayClient
from app.services.replay_market import ReplayMarketClient
from app.services.synthetic_market import SyntheticMarketClient


class MarketConnectionService:
    def __init__(self, database: Database, app_config: AppConfig) -> None:
        self.database = database
        self.app_config = app_config

    def initialize(self) -> MarketConnectionSettings:
        saved = self.database.load_market_connection_settings()
        if saved is not None:
            return saved
        settings = self._defaults_from_environment()
        self.database.save_market_connection_settings(settings)
        return settings

    def save(self, settings: MarketConnectionSettings) -> None:
        self.database.save_market_connection_settings(settings)
        self.database.append_audit_event(
            category="MARKET_DATA",
            action="CONNECTION_SETTINGS_CHANGED",
            entity_type="MARKET_CONNECTION",
            entity_id="singleton",
            actor_type="LOCAL_USER",
            actor_id="desktop-ui",
            payload={
                "mode": settings.mode.value,
                "has_custom_proxy": bool(settings.custom_proxy_url),
                "has_gateway": bool(settings.gateway_url),
                "synthetic_fallback_enabled": settings.synthetic_fallback_enabled,
            },
        )

    def get_status(self, settings: MarketConnectionSettings) -> MarketConnectionStatus:
        proxy = self._effective_proxy(settings)
        route = {
            MarketConnectionMode.DIRECT: "直接连接官方公开接口",
            MarketConnectionMode.SYSTEM_PROXY: (
                f"Windows 系统代理 · {_safe_endpoint(proxy)}"
                if proxy
                else "未检测到 Windows 系统代理"
            ),
            MarketConnectionMode.CUSTOM_PROXY: (
                f"自定义代理 · {_safe_endpoint(settings.custom_proxy_url)}"
            ),
            MarketConnectionMode.REMOTE_GATEWAY: (
                f"只读远程网关 · {_safe_endpoint(settings.gateway_url)}"
            ),
        }[settings.mode]
        return MarketConnectionStatus(
            settings=settings,
            effective_route=route,
            system_proxy_detected=bool(_system_proxy()),
        )

    def build_provider(self, settings: MarketConnectionSettings) -> PublicMarketProvider:
        if self.app_config.market_data_mode == "REPLAY":
            return FallbackMarketProvider([ReplayMarketClient(self.app_config.replay_file)])
        if self.app_config.market_data_mode == "SYNTHETIC":
            return FallbackMarketProvider([SyntheticMarketClient()])

        providers: list[PublicMarketProvider] = []
        proxy = self._effective_proxy(settings)
        if settings.mode is MarketConnectionMode.REMOTE_GATEWAY:
            if settings.gateway_url is None:
                raise ValueError("Remote gateway URL is required")
            providers.append(RemoteGatewayClient(settings.gateway_url))
        else:
            if self.app_config.market_data_mode in {"AUTO", "BINANCE"}:
                providers.append(
                    BinancePublicClient(
                        self.app_config.binance_public_base_url,
                        timeout_seconds=5.0,
                        proxy=proxy,
                    )
                )
            if self.app_config.market_data_mode in {"AUTO", "OKX"}:
                providers.append(
                    OkxPublicClient(
                        self.app_config.okx_public_base_url,
                        timeout_seconds=5.0,
                        proxy=proxy,
                    )
                )
        if settings.synthetic_fallback_enabled:
            providers.append(SyntheticMarketClient())
        return FallbackMarketProvider(providers)

    def diagnose(self, settings: MarketConnectionSettings) -> MarketConnectionDiagnostics:
        probes: list[MarketConnectionProbe] = []
        proxy = self._effective_proxy(settings)
        clients: list[PublicMarketProvider]
        if settings.mode is MarketConnectionMode.REMOTE_GATEWAY:
            clients = [RemoteGatewayClient(settings.gateway_url or "")]
        else:
            clients = [
                BinancePublicClient(
                    self.app_config.binance_public_base_url,
                    timeout_seconds=5.0,
                    proxy=proxy,
                ),
                OkxPublicClient(
                    self.app_config.okx_public_base_url,
                    timeout_seconds=5.0,
                    proxy=proxy,
                ),
            ]
        for client in clients:
            started = perf_counter()
            try:
                server_time = client.fetch_server_time()
                latency_ms = round((perf_counter() - started) * 1000)
                probes.append(
                    MarketConnectionProbe(
                        source=client.source_name,
                        label=client.source_label,
                        success=True,
                        latency_ms=latency_ms,
                        server_time=server_time,
                    )
                )
            except (OSError, RuntimeError, ValueError) as exc:
                probes.append(
                    MarketConnectionProbe(
                        source=client.source_name,
                        label=client.source_label,
                        success=False,
                        error=str(exc),
                    )
                )
            finally:
                client.close()
        return MarketConnectionDiagnostics(
            status=self.get_status(settings),
            tested_at=datetime.now(UTC),
            results=tuple(probes),
        )

    def _defaults_from_environment(self) -> MarketConnectionSettings:
        if self.app_config.market_data_mode == "GATEWAY" and self.app_config.remote_gateway_url:
            return MarketConnectionSettings(
                mode=MarketConnectionMode.REMOTE_GATEWAY,
                gateway_url=self.app_config.remote_gateway_url,
                synthetic_fallback_enabled=self.app_config.synthetic_fallback_enabled,
            )
        return MarketConnectionSettings(
            mode=MarketConnectionMode.DIRECT,
            gateway_url=self.app_config.remote_gateway_url,
            synthetic_fallback_enabled=self.app_config.synthetic_fallback_enabled,
        )

    @staticmethod
    def _effective_proxy(settings: MarketConnectionSettings) -> str | None:
        if settings.mode is MarketConnectionMode.SYSTEM_PROXY:
            return _system_proxy()
        if settings.mode is MarketConnectionMode.CUSTOM_PROXY:
            return settings.custom_proxy_url
        return None


def _system_proxy() -> str | None:
    proxies = getproxies()
    return proxies.get("https") or proxies.get("http")


def _safe_endpoint(value: str | None) -> str:
    if not value:
        return "未配置"
    from urllib.parse import urlparse

    parsed = urlparse(value)
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname}{port}"
