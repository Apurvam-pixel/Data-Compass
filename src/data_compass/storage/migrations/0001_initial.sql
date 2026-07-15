-- Migration 0001: initial schema bootstrap.
--
-- Establishes the schema_migrations ledger (so future migrations can be
-- applied incrementally and idempotently) and a minimal workspace_info
-- table recording when this database was created and by which application
-- version, useful for diagnostics and future restore verification.
--
-- This is intentionally minimal. Later Phase 1 prompts (source registry,
-- ingestion, entity resolution, taxonomy, evidence, etc.) will add their
-- own migrations rather than modifying this one.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version     TEXT PRIMARY KEY,
    applied_at  TEXT NOT NULL,
    description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspace_info (
    id                  TEXT PRIMARY KEY,
    app_version         TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    last_opened_at      TEXT NOT NULL
);
