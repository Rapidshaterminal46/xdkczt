from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from app.domain.models import (
    ClosedKline,
    MarketMicrostructure,
    MarketPriceSnapshot,
    MicrostructureState,
)
from app.services.market_provider import MarketProviderError


class ReplayMarketClient:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._payload: dict[str, object] | None = None
        self.source_name = "HISTORICAL_REPLAY"
        self.source_label = "历史数据回放"
        self.evaluation_eligible = False
        self.feed_kind = "REPLAY"

    def close(self) -> None:
        return None

    def fetch_server_time(self) -> datetime:
        payload = self._load()
        value = payload.get("server_time")
        if value is None:
            return datetime.now(UTC)
        try:
            result = datetime.fromisoformat(str(value))
        except ValueError as exc:
            raise MarketProviderError("Replay file contains invalid server_time") from exc
        return result if result.tzinfo else result.replace(tzinfo=UTC)

    def fetch_closed_klines(
        self,
        *,
        symbol: str,
        interval: str,
        limit: int,
        server_time: datetime,
    ) -> list[ClosedKline]:
        klines = self._load().get("klines")
        if not isinstance(klines, dict) or interval not in klines:
            raise MarketProviderError(f"Replay file is missing {interval} klines")
        try:
            rows = TypeAdapter(list[ClosedKline]).validate_python(klines[interval])
        except ValidationError as exc:
            raise MarketProviderError(f"Replay file contains invalid {interval} klines") from exc
        filtered = [
            item.model_copy(update={"source": self.source_name})
            for item in rows
            if item.symbol == symbol
        ]
        return filtered[-limit:]

    def fetch_price_snapshot(self, *, symbol: str) -> MarketPriceSnapshot:
        payload = self._load().get("snapshot")
        try:
            snapshot = MarketPriceSnapshot.model_validate(payload)
        except ValidationError as exc:
            raise MarketProviderError("Replay file contains an invalid snapshot") from exc
        if snapshot.symbol != symbol:
            raise MarketProviderError("Replay snapshot symbol does not match")
        return snapshot.model_copy(update={"source": self.source_name})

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
            error="当前回放文件不包含盘口和逐笔成交",
        )

    def _load(self) -> dict[str, object]:
        if self._payload is not None:
            return self._payload
        if not self.path.is_file():
            raise MarketProviderError(f"Replay file not found: {self.path}")
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MarketProviderError("Replay file could not be read") from exc
        if not isinstance(payload, dict):
            raise MarketProviderError("Replay file root must be an object")
        snapshot = payload.get("snapshot")
        origin_source = payload.get("origin_source")
        if not isinstance(origin_source, str) and isinstance(snapshot, dict):
            snapshot_source = snapshot.get("source")
            origin_source = snapshot_source if isinstance(snapshot_source, str) else None
        if origin_source:
            self.source_name = f"HISTORICAL_REPLAY:{origin_source}"
            self.source_label = f"历史数据回放 · {origin_source}"
        self.evaluation_eligible = payload.get("evaluation_eligible") is True
        self._payload = payload
        return payload
