# Architecture

## Two-part system: application repository + workspace

Data Compass is deliberately split into two independent things that must
never be conflated:

1. **Application repository** (this Git repo): Python source code, tests,
   docs, configuration templates, migrations, scripts. Tracked in Git,
   safe to push to a private GitHub remote, contains no real marketing
   data or secrets.
2. **Data Compass workspace**: the actual marketing data, the SQLite
   database, logs, exports, backups, quarantine, and processing state.
   Lives outside the repository by default, at a location the user
   configures (`DATA_COMPASS_WORKSPACE_ROOT` or `~/DataCompassWorkspace`
   by default). Never tracked in Git.

This split is what makes the project portable: moving to a new machine
means (a) getting a copy of the repository (via Git or otherwise) and
(b) pointing configuration at a workspace (existing, copied, or new).
Neither half depends on the other's location.

```
<repo>/                          <workspace root>/
  src/data_compass/                source_archive/
  tests/                           database/
  docs/                            processing_state/
  pyproject.toml                   quarantine/
  .gitignore                       exports/
                                    backups/
                                    logs/
                                    temp/
                                    manifests/
```

## Package layout

```
src/data_compass/
  config/       Portable configuration + workspace path resolution
  logging/      Logging bootstrap (console + workspace-relative file log)
  exceptions/   Exception hierarchy
  identifiers/  Stable ID + audit timestamp utilities + UTC parsing
  storage/      SQLite persistence bootstrap, migrations, transaction
                policy, and the run/audit-event/source-custody/
                workbook-profiling repository storage boundary
  domain/       Framework-free domain models: processing runs (runs.py),
                audit events (audit.py, Prompt 2), source custody
                (source.py: SourceRoot/ContentObject/SourceObservation/
                ArchiveObject, Prompt 3), and structural profiling
                (profile.py: DetectedFormat/ProfileStatus/
                SheetVisibility/ProfileWarning/WorkbookProfile/
                WorksheetProfile, Prompt 4). Raw records, master
                entities, etc. remain placeholders for Prompt 6+ (see
                docs/DOMAIN_VOCABULARY.md).
  services/     Application/use-case layer: RunService (Prompt 2),
                SourceRootService / SourceScanService / ManifestService
                (Prompt 3), WorkbookProfilingService / ProfileExportService
                (Prompt 4). Future services (ingestion, entity
                resolution, etc.) land here as their prompts arrive.
  cli/          CLI: init / status / version (Prompt 1), run lifecycle
                and db health commands (Prompt 2), source-root / scan /
                registry / archive / manifest commands (Prompt 3),
                profile commands (Prompt 4)
  infra/        Concrete adapters with no persistence of their own:
                fingerprint.py (streaming SHA-256), discovery.py
                (recursive filesystem walk), archive_store.py
                (content-addressed immutable copy) — Prompt 3;
                zip_safety.py (ZIP-bomb/resource-exhaustion defense),
                format_detection.py (physical format identification),
                ooxml_reader.py (stdlib-only structural reader) —
                Prompt 4.
```

The intended dependency direction, now exercised end-to-end by the
Prompt 2 run/audit-event feature:

```
cli  ->  services  ->  domain
              |
              v
          storage   (repositories implement persistence for domain
                      models; depends on domain, never the other way
                      around)
```

`config`, `logging`, `exceptions`, and `identifiers` are cross-cutting
foundations every layer above may depend on. `infra` now holds real
adapters for file-system scanning/archiving (Prompt 3) and workbook
structural reading (Prompt 4); raw ingestion, schema mapping, and later
layers remain placeholders (Prompt 6+).

## Conceptual layers for Phase 1 (full roadmap)

The following layers are the intended eventual shape of Phase 1 and are
introduced incrementally — see `docs/PHASE_1_ROADMAP.md` for the
prompt-by-prompt schedule and `docs/CAPABILITY_BOUNDARIES.md` for each
subsystem's exact responsibilities and forbidden shortcuts:

1. Source archive / immutable originals
2. Source registry
3. Workbook/file profiling
4. Lossless raw ingestion
5. Schema discovery and semantic mapping
6. Historical segregation preservation
7. Cleaning and normalization
8. Entity resolution and deduplication
9. Taxonomy and multi-dimensional classification
10. Evidence, provenance, and lineage
11. Intelligence and confidence
12. Human review and exception management
13. Validation, reconciliation, and recovery
14. Final compiled outputs and Phase 2 handoff

Prompt 2 (this document's current revision) does not implement any of
these; it builds the run/lifecycle/storage/service contracts they will
all be built on top of.

## Configuration and path resolution

See `src/data_compass/config/settings.py` and `paths.py` for the
authoritative implementation. Summary:

- `AppConfig` is resolved by `load_config()` with precedence: explicit
  argument > environment variable (`DATA_COMPASS_*`) > JSON config file
  (`~/.data_compass/config.json` by default, or
  `DATA_COMPASS_CONFIG_FILE`) > built-in default.
- `WorkspaceLayout` computes every workspace subdirectory from a single
  root (`WorkspaceLayout.from_root(root)`), and `ensure()` creates them
  idempotently and non-destructively.
- No path in application code is hard-coded to a specific machine,
  username, or drive letter. The only machine-derived default is
  `Path.home()`, which is recomputed correctly on every machine.

## Persistence

See `docs/DECISIONS.md` for the full rationale. Summary: SQLite,
single-file, stored at `<workspace>/database/data_compass.db`, schema
managed via versioned `.sql` migration files bundled inside
`data_compass.storage.migrations` and applied idempotently, tracked in a
`schema_migrations` table.

## Processing run model (Prompt 2)

A **processing run** (`data_compass.domain.runs.ProcessingRun`) is a
durable record of one execution of a Data Compass operation. No
operations are implemented yet (no ingestion, no entity resolution,
etc.) — this model exists so that when they arrive, each one has an
obvious, consistent way to record its own execution rather than
inventing its own status tracking.

Fields: `run_id` (stable, random — see "Identifier policy" below),
`run_type` (a free-text operation name, e.g. future `"source_discovery"`),
`status` (see lifecycle below), `created_at` / `started_at` /
`completed_at` / `updated_at` (UTC timestamps — see "Timestamp policy"),
`parent_run_id` (optional correlation to a parent run), `context` (a
small JSON-serializable snapshot of what the run was asked to do),
`summary` and `metrics` (extensible JSON, populated as the run
progresses/completes), and `failure` (populated only when the run fails
— see "Failure model").

`ProcessingRun` instances are **immutable snapshots**: a lifecycle
transition (`run.with_transition(target, at=...)`) returns a *new*
instance rather than mutating the existing one in place, so no caller can
hold a reference that silently goes stale.

## Run lifecycle state machine (Prompt 2)

States (`data_compass.domain.runs.RunStatus`): `pending`, `running`,
`completed`, `completed_with_warnings`, `failed`, `cancelled`,
`interrupted`. The last five are terminal — no further transition is
permitted out of them.

All lifecycle rules live in exactly one place:
`data_compass.domain.runs.validate_transition(current, target)` (and the
`_VALID_TRANSITIONS` table it consults). Every other layer — services,
repositories, the CLI — routes through this function rather than
re-deriving the rules. Permitted transitions:

```
pending    -> running, cancelled
running    -> completed, completed_with_warnings, failed, cancelled, interrupted
(any terminal state) -> (nothing)
```

`interrupted` exists for future recovery/resume logic (Prompt 21): a run
left `running` when a process dies can later be detected and explicitly
marked `interrupted` rather than silently forgotten or wrongly reported as
still running. Nothing implements that detection yet;
`RunService.mark_interrupted()` exists as the transition primitive it
will use.

## Storage boundaries (Prompt 2)

`data_compass.storage.runs_repository.RunRepository` and
`data_compass.storage.audit_repository.AuditEventRepository` are the
*only* modules permitted to write raw SQL against `processing_runs` and
`audit_events`. Domain code and service code never construct SQL
themselves.

These are concrete classes, not a `typing.Protocol`/ABC pair with a
separate interface — see `docs/DECISIONS.md` for why that would be
premature abstraction with exactly one backend (SQLite) in play. Every
repository method takes an already-open connection and does not manage
transactions or connection lifetime; that is the service layer's job.

`AuditEventRepository` deliberately exposes no update or delete method —
append-only is enforced at the API surface, not just by convention or
comment (`tests/unit/test_audit_repository.py` asserts this directly).

## Transaction policy (Prompt 2)

`data_compass.storage.database.transaction(conn)` is the one sanctioned
transaction boundary:

- The connection owner (always a service method, never the CLI directly)
  wraps a unit of work in `with transaction(conn):`.
- Successful exit commits exactly once; any exception rolls back and
  re-raises unchanged.
- Nesting is **not** supported — SQLite has no true nested transactions,
  and emulating them via savepoints was judged unnecessary complexity for
  Phase 1's scale. A unit of work is one flat `transaction()` block;
  composing two operations means giving them one connection and one
  outer block, not two nested calls.
- `transaction()` never closes the connection. `RunService` methods each
  open their own connection, do their work in exactly one `transaction()`
  block, and close the connection before returning — so callers never
  receive a connection or need to reason about its lifecycle.

Verified directly in `tests/unit/test_transactions.py`: successful
multi-step work commits together, a raised exception mid-block rolls back
*everything* in that block (including statements that ran before the
exception), a `PRIMARY KEY` constraint violation on the second statement
of a block rolls back the first, and the same connection remains fully
usable for a subsequent transaction after a rollback.

## Timestamp policy (Prompt 2)

All persisted timestamps are timezone-aware UTC. `data_compass.identifiers`
provides the complete, centralized toolset:

- `utcnow()` — the single source of "now" (tests can patch this one
  function rather than scattering `datetime.now()` calls).
- `utcnow_iso()` — canonical serialized form: ISO-8601 with a `+00:00`
  UTC offset (e.g. `2026-07-15T06:42:57.452692+00:00`).
- `parse_utc_iso(value)` — the single sanctioned way to parse a
  timestamp back. Accepts both the `+00:00` form this module produces and
  a trailing `Z` (common in external data); rejects naive
  (timezone-less) strings outright, since every persisted Data Compass
  timestamp must carry explicit UTC information.

Display/local-time conversion is explicitly out of scope for Phase 1 —
it is a future Phase 2 presentation concern, not a data-storage concern.

## Identifier policy (Prompt 2, hardening Prompt 1)

Two identifier kinds, both already implemented in
`data_compass.identifiers`, and both used by the Prompt 2 run/audit-event
model:

- **Random / generated** (`new_id()`, UUID4): for entities whose identity
  is *not* derivable from content — processing runs, audit events, and
  (later) review cases. Two otherwise-identical processing runs created
  in the same millisecond must never collide or be treated as the same
  run.
- **Deterministic / content-derived** (`deterministic_id(*parts)`): for
  entities that should be recognized as "the same thing" across repeated
  processing. First real use is Prompt 3's source-custody identity model:
  `content_id = deterministic_id(algorithm, digest, namespace=...)` and
  `archive_id = deterministic_id(content_id, namespace=...)` (see
  `docs/DECISIONS.md` D12) -- the same ordered `parts` tuple and
  `namespace` always produce the same ID, which is what makes re-scanning
  identical bytes idempotent without a separate uniqueness check.

Neither identifier kind depends on machine paths, row position, or
insertion order. Database-local identifiers (auto-increment integers)
are deliberately not used anywhere in the schema — every primary key is
one of the two kinds above, so IDs remain stable if a table is ever
exported, re-imported, or merged across workspaces.

## Audit-event foundation (Prompt 2)

`data_compass.domain.audit.AuditEvent` records that the system or a user
*did something*, at a point in time: run created, started, completed,
failed, etc. Append-only, persisted via `AuditEventRepository` (no
update/delete method exists on it at all).

**This is explicitly not provenance/evidence** (Phase 1 Prompt 17).
Audit events answer "what action, when"; provenance later answers "why
does this data fact exist, and where did it come from". An audit event
may reference a run; it never attempts to explain the lineage of a data
value, and no future subsystem may treat the audit-event log as a
substitute for real provenance tracking (see
`docs/CAPABILITY_BOUNDARIES.md`).

## Failure model (Prompt 2)

`data_compass.domain.runs.FailureCategory` distinguishes three kinds of
durable run failure: `validation` (expected business-rule/input failure),
`operational` (recoverable, e.g. a transient I/O error), and `internal`
(unexpected — a bug). `FailureInfo` persists a safe category, a short
code, a human-readable message, a timestamp, and small structured
context — deliberately **not** a raw stack trace or unbounded exception
internals. Application logs may retain full technical detail (see
`data_compass.logging`); persisted run failures and CLI JSON output must
not.

## Service / use-case boundary (Prompt 2)

`data_compass.services.RunService` is the application-service boundary:
the CLI calls `create_run` / `start_run` / `complete_run` / `fail_run` /
`cancel_run` / `get_run` / `list_runs` / `run_history` / `run_summary` —
it never imports `RunRepository` or opens a database connection itself.
Lifecycle rules are enforced exactly once (inside `ProcessingRun.
with_transition`, called from the service's `_transition` helper); the
CLI and storage layer do not re-implement or duplicate them.

Any future admin interface or Phase 2 integration must go through
`RunService` (or an equivalent future service) the same way — this
boundary is what prevents the "hidden coupling" and "incompatible
assumptions" Prompt 2 was scoped to prevent.

## Schema evolution policy (Prompt 2, hardening Prompt 1)

- Migrations (`data_compass/storage/migrations/*.sql`) are ordered by
  filename and immutable once released: `0001_initial.sql` is never
  edited; `0002_processing_runs.sql` added the run/audit-event tables
  additively, and any future migration follows the same pattern.
- `apply_migrations()` applies each not-yet-applied migration inside one
  `transaction()` block covering both the migration's DDL and its
  `schema_migrations` ledger row — a failure raises `StorageError` rather
  than silently recording a broken migration as applied.
- A workspace created under Prompt 1 (only `0001_initial` applied)
  upgrades safely and automatically the next time `apply_migrations()`
  runs (e.g. via `data-compass init` or any service call that bootstraps
  the database) — verified directly in
  `tests/integration/test_migrations.py` by simulating a Prompt-1-only
  database and confirming the upgrade path adds exactly the new tables
  without touching the old ones.
- A fresh workspace initializes directly to the latest schema (both
  migrations applied in one pass).
- Repeated `apply_migrations()` calls are idempotent (no duplicate
  application, no errors) and migration history remains fully inspectable
  via the `schema_migrations` table.

## Database integrity baseline (Prompt 2)

Configured in `data_compass.storage.database.get_connection()`:
`PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`, `PRAGMA
synchronous = FULL`. Journal mode is deliberately left at SQLite's
default (rollback journal), not WAL — WAL would improve concurrent
throughput but introduces extra `-wal`/`-shm` files that would break the
"the database is one file you can copy to back it up" story. Full
rationale in the `storage/database.py` module docstring and
`docs/DECISIONS.md`.

`database_health(database_file)` reports schema version, whether the
database is up to date with the latest bundled migration, a
`PRAGMA quick_check` integrity result, and foreign-key-violation count —
without exposing any workspace/business data. `database_status()` remains
the lighter snapshot embedded in `status`; `database_health()` is the
deeper diagnostic behind `db health`.

## Performance and scale discipline (Prompt 2)

Phase 1 is not designed for billions of rows, but avoids decisions that
would make later scale impossible: `processing_runs` and `audit_events`
both have indexes on every expected lookup column (`status`, `run_type`,
`created_at`, `parent_run_id`, `run_id`, `event_type`, `occurred_at`);
every list operation (`RunRepository.list`, `AuditEventRepository.
list_for_run` / `list_recent`) takes a bounded `limit` that is capped
server-side (`MAX_LIST_LIMIT`) regardless of what a caller requests, so
no code path can accidentally trigger an unbounded full-table load; and
summary/count queries (`count_by_status`) use `GROUP BY` aggregation
rather than loading individual rows into Python to count them.

## CLI

`data-compass` (installed console script) / `python -m
data_compass.cli.main` provides, as of Prompt 2:

- `init` — resolve config, create workspace directories, bootstrap the
  database.
- `status` — report configuration, workspace, database, and run-summary
  status as JSON.
- `version` — report the installed application version.
- `db health` — deeper database health/integrity report as JSON.
- `run create --type T [--context JSON] [--parent-run-id ID]` — create a
  processing run.
- `run start ID` / `run complete ID [--summary JSON] [--warnings]` /
  `run fail ID --category C --code CODE --message MSG` / `run cancel ID`
  — lifecycle transitions.
- `run list [--status S] [--type T] [--limit N]` — list recent runs.
- `run show ID` — a single run plus its full audit-event history.

Every `run`/`db` command goes through `RunService` — see "Service /
use-case boundary" above.

Prompt 3 adds, all going through `SourceRootService` / `SourceScanService`
/ `ManifestService` (never storage/SQL directly):

- `source-root register --label L --path P [--metadata JSON]` / `list
  [--active-only]` / `show ID` / `deactivate ID` / `reactivate ID`.
- `scan --source-root ID [--no-archive]` — discover, fingerprint,
  optionally archive, and register everything beneath a source root;
  returns the run ID and full counters.
- `registry list --source-root ID [--history] [--limit N]` / `show
  OBSERVATION_ID` / `duplicates [--limit N]`.
- `archive list [--status S]` / `verify --content-id ID`.
- `manifest export --output PATH [--include-machine-paths] [--source-root
  ID] [--history]`.

See `docs/SOURCE_CUSTODY.md` for the full source-custody design this CLI
surface sits on top of.

Prompt 4 adds, all going through `WorkbookProfilingService` /
`ProfileExportService` (never storage/SQL directly):

- `profile content --content-id ID` — structurally profile a single
  archived content object.
- `profile pending [--limit N]` — profile a bounded batch of
  not-yet-profiled archived content.
- `profile list [--status S] [--limit N]` — list workbook profiles.
- `profile show WORKBOOK_PROFILE_ID` — a workbook profile plus its
  worksheets and warnings.
- `profile worksheets WORKBOOK_PROFILE_ID` / `profile warnings
  WORKBOOK_PROFILE_ID` — inspect just one facet.
- `profile export --output PATH [--status S]` — portable JSON export of
  the structural-profiling registry.

See `docs/WORKBOOK_PROFILING.md` for the full design. Raw ingestion and
any real data-processing feature remain out of scope until Prompt 6 (see
`docs/PHASE_1_ROADMAP.md`).

## Source custody subsystem (Prompt 3)

Full design write-up: `docs/SOURCE_CUSTODY.md`. Summary of how it fits
the existing architecture:

- **Migration:** `0003_source_registry.sql` adds four additive tables
  (`source_roots`, `content_objects`, `source_observations`,
  `archive_objects`) with the indexes needed for the expected lookups
  (root+path, content ID, discovery run, current/historical, archive
  status, duplicate detection). No raw file bytes are stored in SQLite.
- **Domain:** `data_compass.domain.source` -- framework-free dataclasses
  mirroring the Prompt 2 pattern (frozen, no SQL, no I/O).
- **Infra:** `data_compass.infra.fingerprint` (streaming SHA-256 +
  change-during-observation detection), `data_compass.infra.discovery`
  (conservative recursive walk with self-ingestion pruning), and
  `data_compass.infra.archive_store` (content-addressed, atomic,
  verifiable immutable archive) -- all framework-free adapters with no
  persistence of their own.
- **Storage:** four new repositories
  (`source_root_repository.py`/`content_repository.py`/
  `source_observation_repository.py`/`archive_repository.py`), following
  the same "concrete class, takes an open connection, no transaction
  management" pattern as `RunRepository`/`AuditEventRepository` (D7).
- **Services:** `SourceRootService` (registration + mandatory workspace
  overlap protection), `SourceScanService` (the one orchestrator tying
  discovery/fingerprint/archive/registry/run/audit together), and
  `ManifestService` (portable export) -- CLI and any future caller go
  through these, never storage directly, consistent with the Prompt 2
  service/use-case boundary.
- **Identifiers:** first real use of `deterministic_id` (D12) -- content
  and archive identity are derived from the bytes themselves, not
  randomly generated, which is what makes re-scanning idempotent.
- **Runs/audit:** every scan is a `source_scan` processing run (Prompt 2
  lifecycle), completing with warnings if any isolated file failed, and
  failing outright only for integrity-threatening problems (D14); exactly
  one `source_scan_summary` audit event per scan, never one per file
  (D15).

This subsystem does not open, parse, or interpret the *contents* of any
file -- see `docs/CAPABILITY_BOUNDARIES.md` "Source archive and
registry" for the exact boundary with workbook profiling (Prompt 4-5).

## Workbook structural profiling subsystem (Prompt 4)

Full design write-up: `docs/WORKBOOK_PROFILING.md`. Summary of how it
fits the existing architecture:

- **Migration:** `0004_workbook_profiles.sql` adds three additive tables
  (`workbook_profiles`, `worksheet_profiles`, `profile_warnings`) with a
  unique index on `(content_id, profiler_name, profiler_version)` (the
  identity/idempotency guarantee) and the indexes needed for status/run/
  content lookups. No cell business content is stored in any of these
  tables.
- **Domain:** `data_compass.domain.profile` -- framework-free dataclasses/
  enums (`DetectedFormat`, `ProfileStatus`, `SheetVisibility`,
  `ProfileWarning`, `WorkbookProfile`, `WorksheetProfile`), mirroring the
  Prompt 2/3 pattern.
- **Infra:** `data_compass.infra.zip_safety` (declared-size pre-check +
  bounded-read wrapper -- ZIP-bomb/resource-exhaustion defense),
  `data_compass.infra.format_detection` (physical format identification
  independent of declared extension), `data_compass.infra.ooxml_reader`
  (stdlib-only structural reader -- `zipfile` + `xml.etree.ElementTree`,
  never openpyxl, see D16) -- all framework-free adapters returning plain
  data, no persistence of their own.
- **Storage:** three new repositories
  (`workbook_profile_repository.py`/`worksheet_profile_repository.py`/
  `profile_warning_repository.py`), following the same "concrete class,
  takes an open connection, no transaction management" pattern as the
  Prompt 2/3 repositories (D7). Re-profiling the same identity upserts
  the workbook-profile row and wholesale-replaces its child worksheet/
  warning rows (D17).
- **Services:** `WorkbookProfilingService` (single-content and bounded-
  batch profiling orchestration, status mapping per format category) and
  `ProfileExportService` (portable JSON export, mirroring
  `ManifestService`'s pagination discipline) -- CLI and any future caller
  go through these, never storage directly.
- **Identifiers:** `workbook_profile_id`/`worksheet_profile_id` extend
  the deterministic-ID pattern (D12) to profiler identity (D17), making
  re-profiling idempotent by construction.
- **Runs/audit:** every `profile content` call is a `workbook_profiling`
  processing run; every `profile pending` batch is a
  `workbook_profiling_batch` run. One bad/unsupported workbook never
  aborts the rest of a batch, mirroring the Prompt 3 isolated-failure
  policy (D14).

This subsystem always reads from the Prompt 3 immutable archive, never
from a source root's current location, and never executes macros,
evaluates formulas, or follows hyperlinks/external references -- see
`docs/DATA_INVARIANTS.md` #14 and `docs/CAPABILITY_BOUNDARIES.md`
"Workbook profiling" for the exact boundary with raw ingestion and
schema mapping (Prompts 6-9).
