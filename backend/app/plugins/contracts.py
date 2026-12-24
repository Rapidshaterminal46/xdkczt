from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.domain.models import ClosedKline, MarketPriceSnapshot
from app.domain.trading import StrategyDecision


@dataclass(frozen=True)
class FactorContext:
    symbol: str
    source: str
    as_of: datetime
    price: MarketPriceSnapshot
    klines: Mapping[str, tuple[ClosedKline, ...]]


class FactorOutput(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    label: str
    version: str
    as_of: datetime
    value: Decimal | str | bool
    metadata: dict[str, str] = Field(default_factory=dict)


class FactorPlugin(Protocol):
    key: str
    version: str
    required_intervals: frozenset[str]

    def evaluate(self, context: FactorContext) -> FactorOutput: ...


@dataclass(frozen=True)
class StrategyContext:
    symbol: str
    source: str
    as_of: datetime
    account_equity: Decimal
    price: MarketPriceSnapshot
    factors: Mapping[str, FactorOutput]


class StrategyPlugin(Protocol):
    key: str
    version: str
    required_factors: frozenset[str]

    def evaluate(self, context: StrategyContext) -> StrategyDecision: ...
