from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from app.domain.trading import InformationItem
from app.persistence.database import Database


class InformationPlugin(Protocol):
    plugin_id: str
    critical: bool

    def fetch(self) -> list[InformationItem]: ...


REGISTERED_SOURCES = (
    ("FEDERAL_RESERVE", "Federal Reserve FOMC calendar", True),
    ("BLS", "U.S. CPI and employment release calendar", True),
    ("BEA", "U.S. PCE release calendar", True),
    ("SOLANA_STATUS", "Solana official network status", True),
    ("BINANCE_ANNOUNCEMENTS", "Binance public announcements", True),
    ("SEC_STRATEGY", "SEC and Strategy filings", False),
    ("X_KOL_WHITELIST", "X whitelist and KOL research", False),
    ("CRYPTO_CONFERENCES", "Crypto conference events", False),
)


class InformationService:
    def __init__(self, database: Database) -> None:
        self.database = database

    def initialize(self) -> None:
        now = datetime.now(UTC)
        if self.database.list_information_items(limit=1):
            return
        for source, title, critical in REGISTERED_SOURCES:
            self.database.save_information_item(
                InformationItem(
                    event_id=f"SOURCE_REGISTERED:{source}",
                    source=source,
                    title=f"{title} 已注册，等待首次可信同步",
                    event_type="SOURCE_STATUS",
                    published_at=now,
                    first_observed_at=now,
                    reliability="OFFICIAL" if critical else "OPTIONAL",
                    impact="NEUTRAL",
                    classification="FACT",
                    is_hard_gate=critical,
                    blocks_entry=critical,
                )
            )

    def macro_clear(self, *, practice_mode: bool) -> bool:
        if practice_mode:
            return True
        items = self.database.list_information_items()
        critical_statuses = [
            item for item in items if item.event_type == "SOURCE_STATUS" and item.is_hard_gate
        ]
        return bool(critical_statuses) and not any(item.blocks_entry for item in critical_statuses)

    def list_items(self) -> list[InformationItem]:
        return self.database.list_information_items()
