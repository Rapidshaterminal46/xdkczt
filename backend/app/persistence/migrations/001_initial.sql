CREATE TABLE IF NOT EXISTS system_runtime (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    environment TEXT NOT NULL CHECK (environment = 'PAPER_LOCAL'),
    state TEXT NOT NULL,
    execution_mode TEXT NOT NULL CHECK (execution_mode = 'DISABLED'),
    boot_id TEXT NOT NULL,
    boot_count INTEGER NOT NULL CHECK (boot_count >= 0),
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    app_version TEXT NOT NULL,
    blockers_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    category TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    actor_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL UNIQUE
);

CREATE TRIGGER IF NOT EXISTS audit_events_no_update
BEFORE UPDATE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_events_no_delete
BEFORE DELETE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit events are append-only');
END;

