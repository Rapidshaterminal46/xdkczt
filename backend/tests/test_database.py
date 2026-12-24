import sqlite3
from pathlib import Path

import pytest
from app.persistence.database import Database


def test_audit_events_are_chained_and_append_only(tmp_path: Path) -> None:
    database = Database(tmp_path / "runtime.db")
    database.migrate()

    first = database.append_audit_event(
        category="TEST",
        action="FIRST",
        entity_type="TEST_ENTITY",
        entity_id="one",
        payload={"value": 1},
    )
    second = database.append_audit_event(
        category="TEST",
        action="SECOND",
        entity_type="TEST_ENTITY",
        entity_id="two",
        payload={"value": 2},
    )

    assert second.previous_hash == first.event_hash
    assert database.verify_audit_chain() is True

    with (
        database.connect() as connection,
        pytest.raises(sqlite3.DatabaseError, match="append-only"),
    ):
        connection.execute("DELETE FROM audit_events WHERE sequence = 1")
