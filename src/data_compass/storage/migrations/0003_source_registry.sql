-- Migration 0003: source archive and file registry (Prompt 3).
--
-- Additive only: does not modify schema_migrations, workspace_info,
-- processing_runs, or audit_events from migrations 0001/0002.
--
-- Four tables model the source-custody subsystem, deliberately kept
-- separate rather than collapsed into one wide table (see
-- docs/DOMAIN_VOCABULARY.md and docs/DECISIONS.md):
--
-- source_roots       -- a user-registered, explicitly-scanned location.
-- content_objects    -- content identity: exact bytes, deduplicated by
--                       (algorithm, digest). Independent of any path.
-- source_observations -- source occurrence/location: "this content was
--                       observed at this path, under this source root,
--                       at this time". History-preserving: a changed
--                       path gets a new row: is_current=1 marks the
--                       latest state for a given (source_root, path).
-- archive_objects    -- the immutable, content-addressed archived copy
--                       for a content object (at most one per content
--                       object; many observations may share it).
--
-- No file bytes are stored in SQLite; archived bytes live on disk under
-- <workspace>/source_archive/ (see docs/SOURCE_CUSTODY.md).

CREATE TABLE IF NOT EXISTS source_roots (
    source_root_id   TEXT PRIMARY KEY,
    label            TEXT NOT NULL,
    root_path        TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    active           INTEGER NOT NULL DEFAULT 1,
    metadata_json    TEXT NOT NULL DEFAULT '{}'
);

-- Labels are how humans refer to a source root; must be unique so a CLI
-- command can resolve "register a root named X twice" as a clear error
-- rather than a silent duplicate.
CREATE UNIQUE INDEX IF NOT EXISTS idx_source_roots_label
    ON source_roots (label);

CREATE TABLE IF NOT EXISTS content_objects (
    content_id     TEXT PRIMARY KEY,
    algorithm      TEXT NOT NULL,
    digest         TEXT NOT NULL,
    size_bytes     INTEGER NOT NULL,
    first_seen_at  TEXT NOT NULL
);

-- The core deduplication constraint: the same (algorithm, digest) can
-- only ever correspond to one content_object row.
CREATE UNIQUE INDEX IF NOT EXISTS idx_content_objects_algorithm_digest
    ON content_objects (algorithm, digest);

CREATE TABLE IF NOT EXISTS source_observations (
    observation_id       TEXT PRIMARY KEY,
    source_root_id       TEXT NOT NULL REFERENCES source_roots (source_root_id),
    relative_path        TEXT NOT NULL,
    filename             TEXT NOT NULL,
    extension            TEXT NOT NULL,
    file_classification  TEXT NOT NULL,
    content_id           TEXT NULL REFERENCES content_objects (content_id),
    observed_size_bytes  INTEGER NULL,
    observed_mtime       TEXT NULL,
    discovery_run_id     TEXT NOT NULL REFERENCES processing_runs (run_id),
    discovered_at        TEXT NOT NULL,
    last_confirmed_at    TEXT NOT NULL,
    last_confirmed_run_id TEXT NOT NULL REFERENCES processing_runs (run_id),
    outcome              TEXT NOT NULL,
    failure_category     TEXT NULL,
    failure_code         TEXT NULL,
    failure_message      TEXT NULL,
    is_current           INTEGER NOT NULL DEFAULT 1
);

-- Expected lookups: current state of a specific (root, path); every
-- observation (current and historical) for a path; every observation
-- sharing a content identity (duplicate detection); everything from one
-- discovery run; filtering by current/historical state.
CREATE INDEX IF NOT EXISTS idx_source_observations_root_path
    ON source_observations (source_root_id, relative_path);
CREATE INDEX IF NOT EXISTS idx_source_observations_content_id
    ON source_observations (content_id);
CREATE INDEX IF NOT EXISTS idx_source_observations_run
    ON source_observations (discovery_run_id);
CREATE INDEX IF NOT EXISTS idx_source_observations_is_current
    ON source_observations (is_current);

CREATE TABLE IF NOT EXISTS archive_objects (
    archive_id             TEXT PRIMARY KEY,
    content_id             TEXT NOT NULL REFERENCES content_objects (content_id),
    archive_relative_path  TEXT NOT NULL,
    algorithm              TEXT NOT NULL,
    digest                 TEXT NOT NULL,
    size_bytes             INTEGER NOT NULL,
    status                 TEXT NOT NULL,
    archived_at            TEXT NOT NULL,
    last_verified_at       TEXT NULL
);

-- At most one archive object per content object.
CREATE UNIQUE INDEX IF NOT EXISTS idx_archive_objects_content_id
    ON archive_objects (content_id);
CREATE INDEX IF NOT EXISTS idx_archive_objects_status
    ON archive_objects (status);
