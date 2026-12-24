# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from pathlib import Path

import pytest
from app.config import AppConfig, RuntimeEnvironment
from pydantic import ValidationError


def test_only_paper_local_environment_is_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADING_APP_ENV", "LIVE_CONFIRM_REQUIRED")

    with pytest.raises(ValueError, match="Only PAPER_LOCAL"):
        AppConfig.from_environment()


def test_non_loopback_binding_is_rejected() -> None:
    with pytest.raises(ValidationError, match="loopback"):
        AppConfig(host="0.0.0.0")


def test_non_official_market_endpoint_is_rejected() -> None:
    with pytest.raises(ValidationError, match="official Binance"):
        AppConfig(binance_public_base_url="https://example.com")


def test_default_config_has_no_exchange_environment() -> None:
    config = AppConfig(database_path=Path("paper.db"))

    assert config.environment is RuntimeEnvironment.PAPER_LOCAL
