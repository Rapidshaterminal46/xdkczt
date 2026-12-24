# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime

import httpx
from pydantic import TypeAdapter, ValidationError

from app.domain.models import (
    ClosedKline,
    MarketMicrostructure,
    MarketPriceSnapshot,
    MicrostructureState,
)
from app.services.market_provider import MarketProviderError


class RemoteGatewayClient:
    """Normalized read-only feed. The gateway has no account or order endpoints."""

    default_source_name = "REMOTE_GATEWAY"
    default_source_label = "只读远程行情网关"
    evaluation_eligible = True
    feed_kind = "REAL"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 5.0,
        proxy: str | None = None,
        trust_env: bool = False,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
            proxy=proxy,
            trust_env=trust_env,
            headers={"Accept": "application/json", "User-Agent": "sol-paper-trader/1.0"},
        )
        self._source_name = self.default_source_name
        self._source_label = self.default_source_label

    @property
    def source_name(self) -> str:
        return self._source_name

    @property
    def source_label(self) -> str:
        return self._source_label

    def close(self) -> None:
        self._client.close()

    def fetch_server_time(self) -> datetime:
        payload = self._get("/v1/time")
        try:
            self._source_name = str(payload["source"])
            self._source_label = f"远程网关 · {self._source_name}"
            return datetime.fromisoformat(str(payload["server_time"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketProviderError("Gateway returned invalid server time") from exc

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        payload = self._get(
            "/v1/klines",
            params={"symbol": symbol, "interval": interval, "limit": limit},
        )
        try:
            rows = TypeAdapter(list[ClosedKline]).validate_python(payload)
        except ValidationError as exc:
            raise MarketProviderError("Gateway returned invalid klines") from exc
        if any(item.source != self._source_name for item in rows):
            raise MarketProviderError("Gateway mixed market sources in one response")
        return rows

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot:
        payload = self._get("/v1/snapshot", params={"symbol": symbol})
        try:
            snapshot = MarketPriceSnapshot.model_validate(payload)
        except ValidationError as exc:
            raise MarketProviderError("Gateway returned an invalid snapshot") from exc
        if snapshot.source != self._source_name:
            raise MarketProviderError("Gateway source changed during refresh")
        return snapshot

    def fetch_microstructure(
        self, *, symbol: str, depth: int, trades: int
    ) -> MarketMicrostructure:
        del depth, trades
        return MarketMicrostructure(
            symbol=symbol,
            source=self.source_name,
            source_label=self.source_label,
            state=MicrostructureState.UNSUPPORTED,
            is_live=False,
            refreshed_at=datetime.now(UTC),
            error="当前只读网关版本尚未提供微观行情接口",
        )

    def _get(self, path: str, params: dict[str, object] | None = None) -> object:
        try:
            response = self._client.get(path, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise MarketProviderError(f"Remote gateway request failed: {path}") from exc
