# Engineering Decisions

Chronological log of significant engineering decisions and their
rationale. Add a new entry rather than editing history when a decision
changes later.

## D1 — Persistence: SQLite (Prompt 1)

**Decision:** Use a single-file SQLite database at
`<workspace>/database/data_compass.db`, with schema managed by plain
`.sql` migration files applied idempotently and tracked in a
`schema_migrations` table.

**Why:**
- Zero-install, zero-server: matches the hard portability requirement
  that the application must run without any external service.
- A single file is trivially backed up (copy the file) and trivially
  moved between machines with the rest of the workspace.
- ACID transactions and mature tooling are sufficient for Phase 1's
  expected data volumes (fragmented marketing spreadsheets accumulated
  over years, not web-scale data).
- Ships in the Python standard library (`sqlite3`); no runtime dependency.

**Known limitations / future migration path:** limited concurrent-writer
support (acceptable for a single-operator tool); no native network
access for multi-machine concurrent collaboration. If Data Compass later
needs true multi-user concurrent access, PostgreSQL is the anticipated
migration target. The migration-file approach was chosen specifically so
that transition is feasible without a full rewrite of schema-evolution
logic.

## D2 — Application config file format: JSON, not TOML (Prompt 1)

**Decision:** The optional application config file
(`~/.data_compass/config.json`) is JSON, not TOML, even though
`pyproject.toml` (the *project's own* build metadata) is TOML as is
conventional.

**Why:** `tomllib` is standard-library only from Python 3.11 onward;
supporting Python 3.10 would otherwise require the third-party `tomli`
backport. Using JSON keeps Data Compass's application dependencies at
**zero** — installable and runnable with nothing beyond the Python
standard library, which directly serves the portability requirement
that the system must not depend on package-index availability at
runtime. This was validated directly: the development sandbox used to
build Prompt 1 had no PyPI access at all, and the zero-dependency design
meant the application still installed and ran correctly.

## D3 — Build backend: setuptools, not hatchling (Prompt 1)

**Decision:** `pyproject.toml` uses `setuptools>=61` with
`[tool.setuptools.packages.find]` / `[tool.setuptools.package-data]`
rather than `hatchling`.

**Why:** setuptools ships pre-installed in far more base Python
environments than hatchling. Combined with D2 (zero runtime
dependencies), this maximizes the chance that `pip install .` or
`pip install -e .` succeeds on a fresh machine even with degraded or no
network access to PyPI (only the build backend itself needs to be
locally available; with zero declared dependencies there is nothing else
to resolve).

## D4 — Test framework: `unittest` (standard library), pytest-compatible (Prompt 1)

**Decision:** The test suite is written using `unittest.TestCase`
classes and `tempfile.TemporaryDirectory`/`unittest.mock`, runnable via
`python -m unittest discover -s tests` with zero third-party
dependencies. `pytest` remains listed in the optional `dev` extra and
will discover and run the same test files unmodified if installed
(pytest natively supports unittest-style tests).

**Why:** Section 17 of the Phase 1 roadmap requires tests that "must not
require internet access." Depending on pytest for the test *runner itself*
would violate that in any environment without prior PyPI access. Using
the standard library's `unittest` guarantees the test suite always runs,
on any machine with just Python installed, while still supporting pytest
for developers who prefer it.

## D5 — CLI framework: `argparse` (standard library) (Prompt 1)

**Decision:** The CLI (`data_compass.cli.main`) uses `argparse` rather
than a third-party CLI framework (e.g. Typer, Click).

**Why:** Consistent with D2/D4 — zero required runtime dependencies.
`argparse` is fully sufficient for the three commands Prompt 1 needs
(`init`, `status`, `version`); a richer framework can be introduced later
if CLI complexity grows enough to justify the dependency.

## D6 — Migrations bundled inside the package (Prompt 1)

**Decision:** SQL migration files live at
`src/data_compass/storage/migrations/*.sql` (inside the installable
package) rather than in a top-level `migrations/` directory outside
`src/`.

**Why:** Files outside the installed package are not guaranteed to be
present or locatable at runtime once the package is installed
(especially via a wheel). Bundling migrations as package data
(`importlib.resources`) means `bootstrap_database()` can always find and
apply them regardless of how or where Data Compass was installed.

## D7 — Repositories as concrete classes, not `Protocol`/ABC pairs (Prompt 2)

**Decision:** `RunRepository` and `AuditEventRepository`
(`data_compass.storage`) are concrete classes with documented method
contracts, not a formal `typing.Protocol` or `abc.ABC` interface plus a
separate SQLite implementation.

**Why:** There is exactly one storage backend in Phase 1 (SQLite).
Introducing a formal interface for a single implementation is
abstraction with no present consumer — the "avoid abstraction for
abstraction's sake" guidance in the Prompt 2 objective applies directly.
The repository classes' public method signatures already define the
contract a `Protocol` would extract; if a second backend is ever needed,
extracting a `Protocol` from the existing methods is a small, mechanical
refactor at that point, not a redesign.

## D8 — Processing runs and audit events use JSON columns for extensible fields (Prompt 2)

**Decision:** `processing_runs.context_json` / `summary_json` /
`metrics_json` and `audit_events.payload_json` are stored as JSON text
columns rather than normalized relational columns.

**Why:** These fields' shape legitimately varies by `run_type` /
`event_type` and is expected to grow across many future prompts (source
discovery, ingestion, entity resolution, etc. will each want different
context/summary shapes). Normalizing them now would mean either a wide,
mostly-null column set or a migration for every new run type — both
worse than a documented, deliberate trade-off. Fields that need to be
efficiently queried/filtered (`status`, `run_type`, `occurred_at`, etc.)
remain first-class indexed columns; only the genuinely
variable-shaped, display/audit-oriented data is JSON.

## D9 — No database-local (auto-increment) primary keys (Prompt 2)

**Decision:** `processing_runs.run_id` and `audit_events.event_id` are
application-generated random IDs (`data_compass.identifiers.new_id`),
not SQLite `INTEGER PRIMARY KEY AUTOINCREMENT` row IDs.

**Why:** Consistent with the Prompt 1 identifier policy
(`docs/DATA_INVARIANTS.md` #7): identifiers must remain stable and
collision-free even if data is exported, re-imported, or merged across
workspaces — properties an auto-increment integer scoped to one SQLite
file does not have. The small storage/index cost of TEXT UUIDs versus
INTEGER row IDs is judged acceptable at Phase 1's expected scale (see
`docs/ARCHITECTURE.md` "Performance and scale discipline").

## D10 — SQLite integrity baseline: `busy_timeout` + `synchronous=FULL`, journal mode left at default (Prompt 2)

**Decision:** Every connection sets `PRAGMA busy_timeout = 5000` and
`PRAGMA synchronous = FULL` explicitly (in addition to the `PRAGMA
foreign_keys = ON` already set in Prompt 1). Journal mode is left at
SQLite's rollback-journal default; WAL mode is deliberately **not**
enabled.

**Why:** `busy_timeout` gives cheap tolerance for two short-lived
connections briefly overlapping (a real possibility for a single-operator
tool that may run a CLI command while another inspection connection is
open) without adding any real complexity. `synchronous=FULL` is already
SQLite's default for rollback-journal mode; setting it explicitly makes
the durability choice self-documenting rather than silently inherited.
WAL mode was evaluated and rejected for Phase 1: it would improve
concurrent read/write throughput, which Phase 1 does not need yet, at
the cost of creating additional `-wal`/`-shm` files alongside the main
database file — which would break the "the workspace database is one
file you can copy to back it up" property documented in D1 and
`docs/PORTABILITY_AND_RECOVERY.md`. Revisit only if a real concurrency
need arises, updating backup/restore documentation in the same change.

## D11 — Transaction ownership: one flat `transaction()` block per unit of work, no nesting (Prompt 2)

**Decision:** `data_compass.storage.database.transaction(conn)` is a
context manager providing commit-on-success/rollback-on-exception
semantics. It does not support nesting, and no savepoint-based emulation
of nested transactions was implemented.

**Why:** SQLite has no true nested transactions. Emulating them via
`SAVEPOINT`/`RELEASE` is possible but adds real complexity (partial
rollback semantics, interaction with the outer transaction) that Phase
1's actual workloads do not need: every current unit of work (create a
run + append its creation audit event; transition a run + append its
transition audit event) is a single flat sequence of statements. If a
future prompt finds a genuine need to compose two independently
transactional operations, the correct pattern is to give them a shared
connection and one outer `transaction()` block, not nested calls — this
is documented directly in the `transaction()` docstring so future
sessions do not reach for ad hoc nesting.

## D12 — Deterministic IDs for content and archive objects, random IDs for source roots and observations (Prompt 3)

**Decision:** `content_id` = `deterministic_id(algorithm, digest,
namespace="data-compass-content-object")`; `archive_id` =
`deterministic_id(content_id, namespace="data-compass-archive-object")`.
`source_root_id` and `observation_id` remain random (`new_id()`).

**Why:** Content identity and its archive are *derivable from the bytes
themselves* — the same fingerprint must always resolve to the same
`content_id` so that re-scanning the same file (or the same content
under a different path/root) is naturally idempotent without a
check-then-insert race:
`ContentObjectRepository.get_or_create` can safely `INSERT OR IGNORE`
then `SELECT`, because two calls with the same fingerprint can never
mint two different IDs. A source root and a source observation are not
content facts — a source root is a human registration decision and an
observation is a point-in-time event — so they use the existing D9
random-ID policy instead. This directly fulfills the "reserved for
future source-file identity" note left in Prompt 2's identifier-policy
documentation.

## D13 — Immutable archive is content-addressed, not organized by original filename (Prompt 3)

**Decision:** Archived bytes live at
`source_archive/<algorithm>/<digest[0:2]>/<digest[2:4]>/<digest><ext>`,
derived purely from the verified fingerprint, never from the original
filename or path.

**Why:** Content addressing gives three properties for free that a
filename-based layout cannot: (1) identical content from different
paths/source roots/machines always maps to the same archive object, so
storage is naturally deduplicated; (2) two different files can never
collide on the same archive path (barring an actual hash collision,
handled as an integrity emergency via `ArchiveIntegrityError`); (3) the
archive layout itself carries no machine-specific or original-filename
information, which directly serves portability (see
`docs/SOURCE_CUSTODY.md` and the portability test suite). The two-level
hex-prefix sharding (`ab/cd/...`) avoids putting an unbounded number of
files in one directory, a standard content-addressed-storage practice.

## D14 — Isolated file failures produce run-level warnings; archive integrity failures fail the run (Prompt 3)

**Decision:** A single unreadable/unstable file during a scan is
recorded as a `FAILED`/`UNSTABLE` source observation and counted; the
run still completes (marked `COMPLETED_WITH_WARNINGS` if any such file
existed) rather than aborting. An `ArchiveIntegrityError` (an existing
archived object does not match its expected fingerprint) aborts the scan
immediately and fails the run with `FailureCategory.INTERNAL`.

**Why:** These are different classes of problem. A single bad file is
expected, common (permission errors, transient locks, files that vanish
mid-scan on a live filesystem), and recoverable on the next scan — there
is no reason thousands of other genuinely good files should go
unregistered because of one bad one. An archive integrity mismatch,
however, means Data Compass can no longer trust that the bytes at a
supposedly-immutable archive location are what they claim to be; that is
a system-wide trust problem, not a per-file inconvenience, and continuing
to archive more content on top of an already-compromised archive would
risk compounding the damage. See `docs/SOURCE_CUSTODY.md` "Orchestration"
for the full policy and
`tests/unit/test_source_scan_service.py::TestFailureAndWarningPolicy` for
the tests exercising both paths.

## D15 — Audit granularity: one summary event per scan, not one event per file (Prompt 3)

**Decision:** `SourceScanService.scan()` emits exactly one
`source_scan_summary` audit event per scan (carrying the full aggregate
counters), in addition to the standard `RunService` lifecycle events —
never one audit event per discovered/registered file.

**Why:** A real source root can contain thousands of files. An
audit-event-per-file policy would flood the append-only audit log
without adding information beyond what the aggregate counters (in the
run's `summary` and the audit event's `payload`) and the already
bounded-query-able `source_observations` table provide. If a future need
arises to answer "what happened to file X specifically," the correct
place to look is the `source_observations` registry (already indexed by
`(source_root_id, relative_path)` and by `discovery_run_id`), not the
audit log.


## D16 — OOXML structural reader is stdlib-only (`zipfile` + `xml.etree.ElementTree`), never openpyxl (Prompt 4)

**Decision:** `data_compass.infra.ooxml_reader` parses `.xlsx`/`.xlsm`
structure using only `zipfile` and `xml.etree.ElementTree` from the
standard library, deliberately **not** `openpyxl` (or any other
third-party spreadsheet library), even in sandboxes where such libraries
happen to be present.

**Why:** Consistent with D2/D3/D4/D5 -- Data Compass must install and run
with zero runtime dependencies on an arbitrary user machine that may have
no PyPI access at all (a constraint validated directly in Prompt 1's
build environment). A third-party library being available in *this*
development sandbox says nothing about the *deployed* environment. The
one-time engineering cost of hand-rolling a structural (not full-fidelity)
OOXML reader is judged worthwhile because Prompt 4 only needs shape
facts (sheet names, dimensions, counts) -- not full-fidelity cell-value
reading, formula evaluation, or styling, which is where a library like
openpyxl earns its complexity. If a future prompt's requirements grow
enough to need full-fidelity spreadsheet manipulation, that is the point
to revisit this decision explicitly, not to quietly reach for openpyxl
because it happened to be convenient in one session's sandbox.

## D17 — Profiler identity extends the deterministic-ID pattern; profiling always replaces, never refuses, a re-profile of the same identity (Prompt 4)

**Decision:** `workbook_profile_id = deterministic_id(content_id,
profiler_name, profiler_version, namespace="data-compass-workbook-profile")`,
mirroring D12. `WorkbookProfileRepository.upsert` performs `INSERT ... ON
CONFLICT (workbook_profile_id) DO UPDATE`, replacing all fields; child
worksheet-profile/warning rows are replaced wholesale
(delete-then-reinsert) on every re-profile of the same workbook-profile
identity, never accumulated or left stale.

**Why:** Profiling immutable, content-addressed bytes with a fixed
profiler version is a pure function -- the same inputs always produce the
same structural facts. Refusing a second write (as a plain unique
constraint without an upsert path would) would make correcting a
previously `FAILED`/partial profiling attempt require manual deletion;
silently accumulating duplicate rows would make "what is the current
structural profile for this content" an ambiguous query. Upsert-replace
gives both idempotency (same inputs -> same row, by construction, no
race) and correctability (retry a failed attempt safely) for free. A
FAILED profile's own explanation lives in `ProfileWarning` rows plus
`error_count` (see D18), not in row history -- history of profiling
*attempts* (as distinct from current best-known facts) is the
processing-run/audit-event trail's job, consistent with the existing
audit-vs-provenance distinction from Prompt 2.

## D18 — A `FAILED` profile always carries at least one diagnostic warning (Prompt 4)

**Decision:** Whenever `WorkbookProfilingService` resolves a profile's
status to `ProfileStatus.FAILED` -- whether via an `OoxmlStructuralReadError`
during actual reading, or via `_status_for_unsupported` classifying an
`INVALID_ZIP`/`ZIP_NOT_OOXML`/`UNKNOWN` detection result as a failure --
it records exactly one explanatory `ProfileWarning` and sets
`error_count = 1`. `UNSUPPORTED`/`BLOCKED_ENCRYPTED`/`DEFERRED` do not
require an additional warning, since their status value alone is
self-explanatory (see each status's own docstring in
`data_compass.domain.profile.ProfileStatus`).

**Why:** `ProfileStatus.FAILED`'s own docstring promises "see
`error_count` and the associated `ProfileWarning` rows for safe
diagnostic detail" -- a `FAILED` profile with zero warnings and
`error_count=0` would silently break that promise, the same class of gap
as `docs/DATA_INVARIANTS.md` #2 warns against (a record reaching a
terminal state without an explainable reason). This was caught directly
by the initial version of the Prompt 4 test suite
(`tests/unit/test_workbook_profiling_service.py::test_invalid_zip_is_failed`)
failing against the first implementation, which recorded `FAILED` for an
unsupported/invalid detection result without an accompanying warning;
the service was corrected rather than the test weakened.

## D19 — Reported vs. observed worksheet bounds are computed from disjoint sources, never allowed to leak into each other (Prompt 4)

**Decision:** `WorksheetStructure.reported_max_row`/`reported_max_column`
come *only* from the worksheet XML's `<dimension ref="...">` element.
`observed_max_row`/`observed_max_column` come *only* from cells that
actually contain a value, inline string, or formula
(`<v>`/`<is>`/`<f>` presence) -- never from a bare `<row r="N"/>` element
with no populated cells, and never from the reported dimension.

**Why:** Real-world producers sometimes leave a stale, overstated
`<dimension>` after deleting rows/columns without recalculating it, and
some producers emit empty `<row>` shells (e.g. for formatting) with no
actual cell data. If "observed" bounds were allowed to inherit from
either the reported dimension or from empty row shells, the two concepts
would collapse into each other and "observed" would no longer truthfully
mean "cells Data Compass actually found data in." This was caught during
implementation by a failing smoke test (an empty `<row r="3"/>` shell was
initially allowed to inflate `observed_max_row`); the reader was
corrected to compute observed bounds strictly from populated cells,
documented directly in `ooxml_reader.py`'s "row" handling branch and
exercised by
`tests/unit/test_ooxml_reader.py::test_observed_bounds_come_only_from_actual_populated_cells`.
