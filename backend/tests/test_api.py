from pathlib import Path

from app.config import AppConfig
from app.main import create_app
from app.persistence.database import Database
from app.services.runtime import RuntimeService
from fastapi.testclient import TestClient


def _client(database_path: Path) -> TestClient:
    return TestClient(create_app(AppConfig(database_path=database_path, market_data_enabled=False)))


def test_status_is_paper_only_and_execution_is_disabled(tmp_path: Path) -> None:
    with _client(tmp_path / "runtime.db") as client:
        response = client.get("/api/v1/system/status")

        assert response.status_code == 200
        payload = response.json()
        assert payload["environment"] == "PAPER_LOCAL"
        assert payload["state"] == "DEGRADED"
        assert payload["execution_mode"] == "DISABLED"
        assert payload["capabilities"]["exchange_account_access"] is False
        assert payload["capabilities"]["exchange_order_submission"] is False


def test_health_verifies_database_and_audit_chain(tmp_path: Path) -> None:
    with _client(tmp_path / "runtime.db") as client:
        response = client.get("/healthz")

        assert response.status_code == 200
        assert response.json()["database"] == "ok"
        assert response.json()["audit_chain"] == "ok"


def test_restart_increments_boot_count_and_preserves_audit(tmp_path: Path) -> None:
    database_path = tmp_path / "runtime.db"

    with _client(database_path) as client:
        first_count = client.get("/api/v1/system/status").json()["boot_count"]
        first_audit_count = len(client.get("/api/v1/system/audit").json())

    with _client(database_path) as client:
        second_count = client.get("/api/v1/system/status").json()["boot_count"]
        second_audit_count = len(client.get("/api/v1/system/audit").json())

    assert second_count == first_count + 1
    assert second_audit_count > first_audit_count


def test_unclean_restart_is_explicitly_audited(tmp_path: Path) -> None:
    database_path = tmp_path / "runtime.db"
    config = AppConfig(database_path=database_path)
    RuntimeService(config, Database(database_path)).start()

    with _client(database_path) as client:
        events = client.get("/api/v1/system/audit?limit=10").json()

    assert any(event["payload"].get("reason") == "RECOVERING_UNCLEAN_SHUTDOWN" for event in events)


def test_only_local_paper_mutations_exist_and_no_exchange_order_route(tmp_path: Path) -> None:
    app = create_app(AppConfig(database_path=tmp_path / "runtime.db", market_data_enabled=False))
    paths = app.openapi()["paths"]

    assert "/api/v1/proposals/{proposal_id}/decision" in paths
    assert "/api/v1/backtests" in paths
    assert "/api/v1/ai/decision" in paths
    assert "/api/v1/ai/decision/runs" in paths
    assert "/api/v1/paper/manual/orders" in paths
    assert not any("/live/" in path.lower() or "/exchange/" in path.lower() for path in paths)


def test_market_overview_is_read_only_and_explicitly_disabled_in_test_mode(
    tmp_path: Path,
) -> None:
    with _client(tmp_path / "runtime.db") as client:
        response = client.get("/api/v1/market/overview")

    assert response.status_code == 200
    assert response.json()["state"] == "DISABLED"
    assert response.json()["signals_allowed"] is False


def test_market_health_changes_capability_without_enabling_execution(tmp_path: Path) -> None:
    database_path = tmp_path / "runtime.db"
    config = AppConfig(database_path=database_path, market_data_enabled=False)
    runtime = RuntimeService(config, Database(database_path))
    runtime.start()

    runtime.set_market_data_health(ready=True, reason="PUBLIC_MARKET_DATA_READY")
    status = runtime.require_status()

    assert status.capabilities.realtime_market_data is True
    assert status.execution_mode == "DISABLED"
    assert not any(item.startswith("REALTIME_MARKET_DATA_") for item in status.blockers)


def test_market_connection_settings_are_local_persistent_and_read_only(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "runtime.db"
    with _client(database_path) as client:
        response = client.put(
            "/api/v1/market/connection",
            json={
                "mode": "CUSTOM_PROXY",
                "custom_proxy_url": "http://127.0.0.1:7890",
                "gateway_url": None,
                "synthetic_fallback_enabled": True,
            },
        )
        assert response.status_code == 200
        assert response.json()["settings"]["mode"] == "CUSTOM_PROXY"
        assert response.json()["restart_required"] is False

    with _client(database_path) as client:
        saved = client.get("/api/v1/market/connection").json()
        assert saved["settings"]["custom_proxy_url"] == "http://127.0.0.1:7890"
        paths = client.app.openapi()["paths"]
        assert not any("/live/" in path.lower() or "/exchange/" in path.lower() for path in paths)


def test_proxy_credentials_are_rejected(tmp_path: Path) -> None:
    with _client(tmp_path / "runtime.db") as client:
        response = client.put(
            "/api/v1/market/connection",
            json={
                "mode": "CUSTOM_PROXY",
                "custom_proxy_url": "http://user:secret@127.0.0.1:7890",
                "synthetic_fallback_enabled": True,
            },
        )

    assert response.status_code == 422
