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

**Prompt 1 of 22 — Foundation and architecture — complete.**

Implemented: portable configuration, workspace path resolution, logging,
exception hierarchy, identifier/audit utilities, SQLite storage
bootstrap with migrations, and a minimal CLI (`init` / `status` /
`version`). See `docs/IMPLEMENTATION_LEDGER.md` for the authoritative,
up-to-date status.

**Not yet implemented:** source archive/registry, workbook ingestion,
schema mapping, cleaning/normalization, entity resolution, taxonomy,
evidence/provenance, intelligence/confidence scoring, human review
workflows, and the Phase 2 application. Nothing in this list should be
assumed to exist yet.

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
data-compass init      # resolve config, create workspace dirs, bootstrap DB
data-compass status    # report configuration + workspace + database status as JSON
```

`init` and `status` accept `--workspace-root <path>` and `--log-level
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

These are optional and not required to run or test the application.

## Project structure

```
src/data_compass/
  config/       Portable configuration + workspace path resolution
  logging/      Logging bootstrap
  exceptions/   Exception hierarchy
  identifiers/  Stable ID + audit timestamp utilities
  storage/      SQLite persistence bootstrap + bundled migrations
  cli/          Minimal CLI (init / status / version)
  domain/       (placeholder for Prompt 3+)
  services/     (placeholder for Prompt 3+)
  infra/        (placeholder for Prompt 3+)
tests/
  unit/         Fast, isolated unit tests
  integration/  End-to-end bootstrap + portability tests
docs/           Project charter, architecture, invariants, decisions,
                roadmap, acceptance criteria, portability/recovery model,
                implementation ledger
CLAUDE.md       Entry point for future Claude Code / AI coding sessions
pyproject.toml  Project metadata, build config, tool config
.gitignore      Excludes workspace data, secrets, and build artifacts
```

Full architectural detail: `docs/ARCHITECTURE.md`.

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

1–2 foundation · 3 source registry · 4–5 workbook profiling · 6–7
lossless ingestion · 8–9 schema mapping · 10 historical segregation ·
11–12 cleaning/normalization · 13–15 entity resolution · 16 taxonomy ·
17 evidence/provenance · 18–19 intelligence/confidence · 20 human review
· 21 validation/recovery/hardening · 22 final compilation and Phase 2
handoff.
