-- Migration 0002: processing runs and audit events.
--
-- Additive only: does not modify schema_migrations or workspace_info from
-- migration 0001. Adds the durable execution/lifecycle model (Prompt 2)
-- and the minimal append-only audit-event foundation.
--
-- processing_runs: one row per durable execution of a Data Compass
-- operation (source discovery, ingestion, normalization, etc. -- none of
-- which are implemented yet). Status values are the RunStatus enum
-- values from data_compass.domain.runs, persisted as plain text so the
-- database remains inspectable without the application.
--
-- Structured fields (context/summary/metrics) are stored as JSON text
-- rather than normalized columns: their shape legitimately varies by
-- run_type and is expected to grow across future prompts. This is a
-- deliberate, documented trade-off (see docs/DECISIONS.md) -- not a
-- shortcut to avoid schema design.
CREATE TABLE IF NOT EXISTS processing_runs (
    run_id                TEXT PRIMARY KEY,
    run_type              TEXT NOT NULL,
    status                TEXT NOT NULL,
    parent_run_id         TEXT NULL REFERENCES processing_runs (run_id),
    context_json          TEXT NOT NULL DEFAULT '{}',
    summary_json          TEXT NOT NULL DEFAULT '{}',
    metrics_json          TEXT NOT NULL DEFAULT '{}',
    failure_category      TEXT NULL,
    failure_code          TEXT NULL,
    failure_message       TEXT NULL,
    failure_context_json  TEXT NULL,
    failure_occurred_at   TEXT NULL,
    created_at            TEXT NOT NULL,
    started_at            TEXT NULL,
    completed_at          TEXT NULL,
    updated_at            TEXT NOT NULL
);

-- Expected lookups: recent runs by type, runs by status (e.g. "show me
-- anything still RUNNING after a crash"), and child runs of a parent.
CREATE INDEX IF NOT EXISTS idx_processing_runs_status
    ON processing_runs (status);
CREATE INDEX IF NOT EXISTS idx_processing_runs_run_type
    ON processing_runs (run_type);
CREATE INDEX IF NOT EXISTS idx_processing_runs_created_at
    ON processing_runs (created_at);
CREATE INDEX IF NOT EXISTS idx_processing_runs_parent_run_id
    ON processing_runs (parent_run_id);

-- audit_events: append-only log of system/user actions. No UPDATE/DELETE
-- path is exposed anywhere in the application for this table (see
-- data_compass.storage.audit_repository) -- enforced at the application
-- layer since SQLite has no portable, dependency-free trigger-based
-- immutability guarantee worth the added complexity at this scale.
CREATE TABLE IF NOT EXISTS audit_events (
    event_id      TEXT PRIMARY KEY,
    event_type    TEXT NOT NULL,
    occurred_at   TEXT NOT NULL,
    run_id        TEXT NULL REFERENCES processing_runs (run_id),
    actor         TEXT NOT NULL DEFAULT 'system',
    payload_json  TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_audit_events_run_id
    ON audit_events (run_id);
CREATE INDEX IF NOT EXISTS idx_audit_events_event_type
    ON audit_events (event_type);
CREATE INDEX IF NOT EXISTS idx_audit_events_occurred_at
    ON audit_events (occurred_at);
