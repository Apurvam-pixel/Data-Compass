# Data Compass

Data Compass is a portable marketing intelligence system. It transforms
years of fragmented, manually-organized marketing research and data into
a trusted, traceable, structured **Marketing Intelligence Foundation**
for a future Phase 2 analytics application.

This repository is **Phase 1**: the data foundation. It does not (yet)
implement Phase 2's user-facing features (dashboards, search, KPIs,
etc.) — see `docs/PROJECT_CHARTER.md` for the full scope statement and
`docs/PHASE_1_ROADMAP.md` for the 22-prompt implementation plan.

## What Data Compass is not

Not a manufacturing ERP, inventory system, procurement system, MES, QC
system, engineering system, or general operational ERP. See
`docs/PROJECT_CHARTER.md`.

## Current implementation status

**Prompt 4 of 22 — Workbook discovery and structural profiling (Part 1:
safe format identification, workbook inventory, sheet metadata, and
structural boundaries) — complete.**

Implemented so far: portable configuration, workspace path resolution,
logging, exception hierarchy, identifier/audit utilities, SQLite storage
bootstrap with additive migrations, a processing-run domain model with a
centralized lifecycle state machine, an append-only audit-event
foundation, a transaction policy, a storage boundary (repositories) over
SQLite, an application-service layer (`RunService`), database health
reporting (Prompt 2); a full source-custody subsystem (Prompt 3):
explicit source-root registration with mandatory workspace
self-ingestion protection, conservative recursive discovery, streaming
SHA-256 fingerprinting with change-during-observation detection, an
immutable content-addressed archive with atomic copy/verify/reuse,
a source registry that separates content identity from source
occurrence from change history, exact-duplicate detection, and a
portable JSON manifest export; and a workbook structural-profiling
subsystem (Prompt 4): safe magic-byte format identification independent
of file extension, a two-layer ZIP-bomb/resource-exhaustion defense, a
stdlib-only OOXML structural reader (bounded-memory streaming XML parse,
never executes macros/formulas/hyperlinks/external links), workbook and
per-worksheet structural inventory (reported vs. observed dimensions,
merged ranges, formula/hyperlink/comment counts, hidden rows/columns),
idempotent re-profiling via deterministic profile identity, bounded
batch profiling, a portable JSON profile export, and a CLI covering
`version` / `init` / `status` / `db health` / `run *` / `source-root *` /
`scan` / `registry *` / `archive *` / `manifest export` / `profile *`.
See `docs/IMPLEMENTATION_LEDGER.md` for the authoritative, up-to-date
status, `docs/DOMAIN_VOCABULARY.md` for canonical terminology,
`docs/SOURCE_CUSTODY.md` for the full source-custody design, and
`docs/WORKBOOK_PROFILING.md` for the full structural-profiling design.

**Not yet implemented:** raw workbook cell-content ingestion, schema
mapping, cleaning/normalization, entity resolution, taxonomy,
evidence/provenance, intelligence/confidence scoring, human review
workflows, backup/restore, and the Phase 2 application. Nothing in this
list should be assumed to exist yet — see `docs/CAPABILITY_BOUNDARIES.md`
for exactly what each future subsystem will and will not own.

## Requirements

- Python 3.10 or later.
- No third-party runtime dependencies (see `docs/DECISIONS.md` D2/D3/D5
  for why this is a deliberate design choice, not an oversight).

## Setup

```bash
# From the repository root
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # installs the app + pytest/ruff/mypy
```

If you don't have (or don't want) the `dev` extras, `pip install -e .`
is sufficient to run the application — it has no required dependencies.

If your environment has no PyPI access at all, you can still run
everything without installing the package, by pointing `PYTHONPATH` at
`src/`:

```bash
PYTHONPATH=src python -m data_compass.cli.main version
PYTHONPATH=src python -m unittest discover -s tests
```

## Running the application

```bash
data-compass version
data-compass init                    # resolve config, create workspace dirs, bootstrap DB
data-compass status                  # config + workspace + database + run-summary status (JSON)
data-compass db health               # deeper database health/integrity report (JSON)

# Processing-run lifecycle (all go through the RunService application layer):
data-compass run create --type demo_op --context '{"k":"v"}'
data-compass run start <run_id>
data-compass run complete <run_id> --summary '{"rows": 10}'
data-compass run fail <run_id> --category validation --code E_BAD --message "bad input"
data-compass run cancel <run_id>
data-compass run list [--status running] [--type demo_op] [--limit 50]
data-compass run show <run_id>       # run details + full audit-event history

# Source custody (Prompt 3): all go through SourceRootService/SourceScanService/ManifestService
data-compass source-root register --label "Company Drive" --path /path/to/source
data-compass source-root list [--active-only]
data-compass source-root show <source_root_id>
data-compass source-root deactivate|reactivate <source_root_id>
data-compass scan --source-root <source_root_id> [--no-archive]
data-compass registry list --source-root <source_root_id> [--history] [--limit 100]
data-compass registry show <observation_id>
data-compass registry duplicates [--limit 100]
data-compass archive list [--status verified]
data-compass archive verify --content-id <content_id>
data-compass manifest export --output manifest.json [--include-machine-paths] [--source-root ID]

# Workbook structural profiling (Prompt 4): all go through WorkbookProfilingService/ProfileExportService
data-compass profile content --content-id <content_id>
data-compass profile pending [--limit 50]
data-compass profile list [--status parsed] [--limit 100]
data-compass profile show <workbook_profile_id>
data-compass profile worksheets <workbook_profile_id>
data-compass profile warnings <workbook_profile_id>
data-compass profile export --output profiles.json [--status parsed]
```

Every command accepts `--workspace-root <path>` and `--log-level
<LEVEL>` to override configuration for a single invocation.

## Running tests

```bash
python -m unittest discover -s tests    # zero third-party dependencies
# or, if the dev extra is installed:
pytest
```

All tests use temporary directories and an explicit, isolated
environment mapping — they never touch your real home directory, never
require network access, and never require GitHub or Claude Code.

## Quality tooling

If the `dev` extra is installed:

```bash
ruff check .
ruff format .
mypy src
```

These are optional and not required to run or test the application. See
`docs/PHASE_1_ACCEPTANCE_CRITERIA.md` "Quality Baseline" for what has
actually been run and verified versus what remains aspirational pending
real PyPI access.

## Project structure

```
src/data_compass/
  config/       Portable configuration + workspace path resolution
  logging/      Logging bootstrap
  exceptions/   Exception hierarchy
  identifiers/  Stable ID + audit timestamp utilities + UTC parsing
  storage/      SQLite persistence bootstrap, migrations, transaction
                policy, and the run/audit-event repository storage
                boundary
  domain/       Processing-run, audit-event, source-custody, and
                workbook-profile domain models (SourceRoot/ContentObject/
                SourceObservation/ArchiveObject; WorkbookProfile/
                WorksheetProfile/ProfileWarning)
  services/     RunService, SourceRootService, SourceScanService,
                ManifestService, WorkbookProfilingService,
                ProfileExportService application/use-case layer
  cli/          CLI: version / init / status / db health / run * /
                source-root * / scan / registry * / archive * / manifest *
                / profile *
  infra/        Fingerprinting, discovery, and immutable archive adapters
                (Prompt 3); format detection, ZIP safety, and stdlib-only
                OOXML structural reader adapters (Prompt 4)
tests/
  unit/         Fast, isolated unit tests
  integration/  End-to-end bootstrap, migration, and portability tests
docs/           Project charter, architecture, invariants, decisions,
                domain vocabulary, capability boundaries, roadmap,
                acceptance criteria, portability/recovery model,
                implementation ledger
CLAUDE.md       Entry point for future Claude Code / AI coding sessions
pyproject.toml  Project metadata, build config, tool config
.gitignore      Excludes workspace data, secrets, and build artifacts
```

Full architectural detail: `docs/ARCHITECTURE.md`. Canonical
terminology: `docs/DOMAIN_VOCABULARY.md`. Future-subsystem responsibility
boundaries: `docs/CAPABILITY_BOUNDARIES.md`.

## Configuration

Data Compass resolves configuration with this precedence (highest wins):
explicit argument > environment variable > JSON config file > default.

| Setting | Environment variable | Default |
|---|---|---|
| Workspace root | `DATA_COMPASS_WORKSPACE_ROOT` | `~/DataCompassWorkspace` |
| Log level | `DATA_COMPASS_LOG_LEVEL` | `INFO` |
| App environment | `DATA_COMPASS_APP_ENV` | `development` |
| Config file path | `DATA_COMPASS_CONFIG_FILE` | `~/.data_compass/config.json` |

The config file, if present, is a flat JSON object, e.g.:

```json
{
  "workspace_root": "/path/to/your/workspace",
  "log_level": "INFO"
}
```

No secret is required to start the application. Phase 1 does not use
secrets at all.

## Portability model

The application repository (this code) and the Data Compass **workspace**
(actual marketing data, database, logs, exports, backups) are
independent and move separately. The repository is portable Python
source with no hard-coded paths; the workspace is a plain directory you
can copy, sync, or relocate, then point at via
`DATA_COMPASS_WORKSPACE_ROOT`. Full detail, including the target
migration procedure between computers:
`docs/PORTABILITY_AND_RECOVERY.md`.

## Git / GitHub safety

This repository is safe to push to a private GitHub remote: `.gitignore`
excludes the workspace, databases, exports, backups, quarantine
contents, logs, secrets (`.env`, `*.key`, `*.pem`, etc.), and standard
Python/IDE/OS artifacts. GitHub is never a runtime dependency — the
application does not call it and continues to function with no network
access at all.

## Data confidentiality

**Do not commit real marketing datasets, customer lists, or any
confidential business data to this repository.** They belong in the
Data Compass workspace, which is outside version control by design.
Before adding any new data-bearing file or directory, confirm it matches
an existing `.gitignore` pattern or add one.

## Roadmap summary

Phase 1 is a fixed 22-prompt implementation plan. Full table:
`docs/PHASE_1_ROADMAP.md`. High level:

1–2 foundation · 3 source registry (complete) · **4 workbook structural
profiling, Part 1 (complete) · 5 workbook profiling, Part 2** · 6–7
lossless ingestion · 8–9 schema mapping · 10 historical segregation ·
11–12 cleaning/normalization · 13–15 entity resolution · 16 taxonomy ·
17 evidence/provenance · 18–19 intelligence/confidence · 20 human
review · 21 validation/recovery/hardening · 22 final compilation and
Phase 2 handoff.
