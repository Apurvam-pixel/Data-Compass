-- Migration 0004: workbook and worksheet structural profiles (Prompt 4).
--
-- Additive only: does not modify schema_migrations, workspace_info,
-- processing_runs, audit_events (0001/0002), or source_roots/
-- content_objects/source_observations/archive_objects (0003).
--
-- Three tables model structural profiling, deliberately separate from
-- source custody (0003) -- a profile describes the *shape* of a piece of
-- content, never its business meaning, and never its full cell contents:
--
-- workbook_profiles  -- one row per (content_id, profiler_name,
--                       profiler_version): workbook-level structural
--                       facts (sheet count/visibility, defined names,
--                       macro/protection indicators, detected format).
-- worksheet_profiles -- one row per worksheet within a workbook_profile:
--                       sheet-level structural facts (dimension, cell/
--                       formula/merge/hyperlink counts, hidden rows/cols).
-- profile_warnings   -- bounded, structured diagnostic warnings tied to
--                       a workbook_profile and optionally a specific
--                       worksheet_profile.
--
-- No cell business content is stored in any of these tables -- only
-- counts, bounds, flags, and small structured diagnostic context. See
-- docs/WORKBOOK_PROFILING.md.

CREATE TABLE IF NOT EXISTS workbook_profiles (
    workbook_profile_id      TEXT PRIMARY KEY,
    content_id               TEXT NOT NULL REFERENCES content_objects (content_id),
    profiler_name            TEXT NOT NULL,
    profiler_version         TEXT NOT NULL,
    declared_extension       TEXT NOT NULL,
    detected_format          TEXT NOT NULL,
    extension_format_agree   INTEGER NOT NULL,
    reader_backend           TEXT NULL,
    status                   TEXT NOT NULL,
    sheet_count              INTEGER NULL,
    visible_sheet_count      INTEGER NULL,
    hidden_sheet_count       INTEGER NULL,
    very_hidden_sheet_count  INTEGER NULL,
    defined_name_count       INTEGER NULL,
    external_link_count      INTEGER NULL,
    has_macros               INTEGER NULL,
    workbook_protected       INTEGER NULL,
    calc_mode                TEXT NULL,
    date_system              TEXT NULL,
    warning_count            INTEGER NOT NULL DEFAULT 0,
    error_count              INTEGER NOT NULL DEFAULT 0,
    profiling_run_id         TEXT NOT NULL REFERENCES processing_runs (run_id),
    profiled_at               TEXT NOT NULL,
    metadata_json            TEXT NOT NULL DEFAULT '{}'
);

-- The core idempotency constraint: re-profiling the same content with the
-- same profiler name+version always resolves to the same row (see
-- docs/WORKBOOK_PROFILING.md "Profile identity and idempotency").
CREATE UNIQUE INDEX IF NOT EXISTS idx_workbook_profiles_content_profiler
    ON workbook_profiles (content_id, profiler_name, profiler_version);
CREATE INDEX IF NOT EXISTS idx_workbook_profiles_status
    ON workbook_profiles (status);
CREATE INDEX IF NOT EXISTS idx_workbook_profiles_run
    ON workbook_profiles (profiling_run_id);
CREATE INDEX IF NOT EXISTS idx_workbook_profiles_content
    ON workbook_profiles (content_id);

CREATE TABLE IF NOT EXISTS worksheet_profiles (
    worksheet_profile_id   TEXT PRIMARY KEY,
    workbook_profile_id    TEXT NOT NULL REFERENCES workbook_profiles (workbook_profile_id),
    sheet_index            INTEGER NOT NULL,
    sheet_name             TEXT NOT NULL,
    visibility             TEXT NOT NULL,
    internal_sheet_ref     TEXT NULL,
    reported_dimension     TEXT NULL,
    reported_max_row       INTEGER NULL,
    reported_max_column    INTEGER NULL,
    observed_max_row       INTEGER NULL,
    observed_max_column    INTEGER NULL,
    is_empty               INTEGER NOT NULL DEFAULT 0,
    non_empty_cell_count   INTEGER NULL,
    populated_row_count    INTEGER NULL,
    merged_range_count     INTEGER NOT NULL DEFAULT 0,
    formula_cell_count     INTEGER NOT NULL DEFAULT 0,
    hyperlink_count        INTEGER NOT NULL DEFAULT 0,
    comment_count          INTEGER NULL,
    hidden_row_count       INTEGER NOT NULL DEFAULT 0,
    hidden_column_count    INTEGER NOT NULL DEFAULT 0,
    warning_count          INTEGER NOT NULL DEFAULT 0,
    is_complete            INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_worksheet_profiles_workbook
    ON worksheet_profiles (workbook_profile_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_worksheet_profiles_workbook_index
    ON worksheet_profiles (workbook_profile_id, sheet_index);

CREATE TABLE IF NOT EXISTS profile_warnings (
    warning_id            TEXT PRIMARY KEY,
    workbook_profile_id   TEXT NOT NULL REFERENCES workbook_profiles (workbook_profile_id),
    worksheet_profile_id  TEXT NULL REFERENCES worksheet_profiles (worksheet_profile_id),
    code                  TEXT NOT NULL,
    message               TEXT NOT NULL,
    context_json          TEXT NOT NULL DEFAULT '{}',
    occurred_at           TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_profile_warnings_workbook
    ON profile_warnings (workbook_profile_id);
CREATE INDEX IF NOT EXISTS idx_profile_warnings_code
    ON profile_warnings (code);
