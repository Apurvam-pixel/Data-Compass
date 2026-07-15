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
  identifiers/  Stable ID + audit timestamp utilities
  storage/      SQLite persistence bootstrap + bundled migrations
  cli/          Minimal CLI (init / status / version)
  domain/       (placeholder) framework-free domain models — Prompt 3+
  services/     (placeholder) orchestration/use-case logic — Prompt 3+
  infra/        (placeholder) concrete adapters (files, workbooks,
                repositories, backups, future AI providers) — Prompt 3+
```

`domain`, `services`, and `infra` exist as empty architectural boundaries
so later prompts have an obvious, consistent place to add code rather
than growing a monolithic script. The intended dependency direction is:

```
cli  ->  services  ->  domain
              |
              v
            infra   (implements ports used by services; depends on
                      domain, never the other way around)
```

`config`, `logging`, `exceptions`, `identifiers`, and `storage` are
cross-cutting foundations every layer above may depend on.

## Conceptual layers for Phase 1 (full roadmap)

Prompt 1 establishes the foundation only. The following layers are the
intended eventual shape of Phase 1 and are introduced incrementally —
see `docs/PHASE_1_ROADMAP.md` for the prompt-by-prompt schedule:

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

## CLI

`data-compass` (installed console script) / `python -m
data_compass.cli.main` provides:

- `init` — resolve config, create workspace directories, bootstrap the
  database.
- `status` — report configuration, workspace, and database status as
  JSON.
- `version` — report the installed application version.

This is intentionally minimal: it proves the foundation works end-to-end
without implementing any real data-processing feature.
