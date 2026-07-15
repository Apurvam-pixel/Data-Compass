# Portability and Recovery

## Why this matters

Data Compass must survive the user changing computers, drive letters,
usernames, or operating systems. This document describes the target
model; Prompt 1 implements the foundation (config, workspace layout,
SQLite single-file persistence) that later prompts will build a full
backup/restore engine on top of.

## The two things that move independently

1. **The application repository** — moves via Git (local copy, or a
   private GitHub remote as a collaboration/backup point). GitHub is
   never a runtime dependency; if GitHub is unreachable, the application
   still runs, because it never talks to it.
2. **The Data Compass workspace** — moves as a plain directory: copy it
   (external drive, cloud-synced folder, NAS, manual transfer) to the new
   machine, then point configuration at the new location.

## Target migration procedure (conceptual)

1. Obtain or copy the application repository (git clone, or copy the
   folder).
2. Recreate the Python environment (`pip install -e ".[dev]"`, or the
   zero-dependency runtime path — see `docs/DECISIONS.md` D2/D3/D4/D5).
3. Restore or reconnect the Data Compass workspace: copy the workspace
   directory to the new machine (or leave it on an external/synced
   drive), then set `DATA_COMPASS_WORKSPACE_ROOT` to its new path (or
   accept the default `~/DataCompassWorkspace` if that's where it now
   lives).
4. Validate configuration: `data-compass status` reports the resolved
   workspace root, log level, and database status as JSON.
5. Verify database and source integrity: `data-compass status`'s
   `database` section reports whether the database exists and which
   migrations are applied; later prompts will extend this with checksum
   verification against the source archive and manifests.
6. Continue operation.

## What Prompt 1 already proves

- `WorkspaceLayout.from_root(root)` is a pure function of `root`: the
  same root always produces the same layout, and different roots never
  collide (see `tests/integration/test_portability.py`).
- Config resolution never embeds a machine-specific absolute path in
  source code; the only machine-derived value is `Path.home()`, used only
  to compute a *default* that is safely overridden by
  `DATA_COMPASS_WORKSPACE_ROOT`.
- The application was verified end-to-end (`init` → `status`) against
  three independent simulated "machines" (three unrelated temporary
  directory trees standing in for different drives/usernames/operating
  systems) in a single test run, with zero cross-contamination.

## What Prompt 3 adds

- **Source roots are portable by construction.** A source root's
  `source_root_id` and `label` are the stable identity; its `root_path`
  is explicitly documented and implemented as the *current machine's*
  access path, never canonical identity. Restoring the same logical
  source location at a different absolute path on a different machine is
  a re-registration (or a future "repoint" operation), not an identity
  change -- see `docs/SOURCE_CUSTODY.md` "Source location and portability
  model".
- **Content and archive identity are content-addressed.** `content_id`
  and the archive path under `source_archive/` are derived purely from a
  SHA-256 fingerprint, never from any path. The same bytes scanned on two
  different machines, at two completely different absolute paths,
  resolve to byte-identical `content_id`/digest values -- verified
  directly in
  `tests/integration/test_portability.py::TestSourceCustodyPortability`.
- **The source manifest export is portable by default.**
  `data_compass.services.manifest_service.ManifestService.build_manifest()`
  excludes every source root's current `root_path` unless
  `include_machine_paths=True` is explicitly requested -- every other
  field in the export (IDs, labels, relative paths, digests,
  archive-relative paths) is already machine-independent. This is not yet
  a restore mechanism (see below); it is a portable inventory snapshot.

## What Prompt 4 adds

- **Structural profile identity is content-addressed, never path-
  derived.** `workbook_profile_id`/`worksheet_profile_id` are derived
  from `content_id` (itself digest-derived, Prompt 3) plus the profiler
  identity -- never from any filesystem path. The same workbook bytes
  profiled on two independent "machines" (different workspace roots,
  different absolute archive paths) resolve to byte-identical profile
  IDs and identical structural facts -- verified directly in
  `tests/integration/test_portability.py::TestWorkbookProfilingPortability`.
- **The structural-profile export is portable by default**, with no
  opt-in flag needed at all (unlike the Prompt 3 manifest's
  `include_machine_paths` flag): every field a workbook/worksheet profile
  export contains is already machine-independent, because a structural
  profile never captures a machine-specific path or full cell content in
  the first place. See `data_compass.services.profile_export_service.ProfileExportService`
  and `docs/WORKBOOK_PROFILING.md` "Portable structural-profile export".
- **Profiling always reads from the immutable archive**
  (`source_archive/`, Prompt 3), never from a source root's current
  location -- so profiling itself can never depend on, or be broken by,
  a source root's current-machine path changing after a restore.

## What later prompts must add

- An explicit backup command that copies (or snapshots) the workspace
  database, exports a source manifest, and computes integrity checksums.
- A restore command that validates a workspace against its manifest and
  checksums before allowing normal operation to resume. Prompt 3's
  `archive verify` CLI command re-verifies a single archived object's
  fingerprint on demand, which is a building block for this, not the
  restore engine itself.
- Human-review decisions and taxonomy/configuration preservation across
  restore (so re-processing does not re-ask questions the user already
  answered).
- Full hardening of this procedure is explicitly scheduled at Prompt 21
  ("Validation, reconciliation, recovery, portability hardening,
  backup/restore hardening, and full-system hardening").

## GitHub / Git safety

`.gitignore` excludes the workspace, databases, exports, backups,
quarantine contents, logs, secrets, and common Python/IDE/OS artifacts by
default (see the repository root `.gitignore`). This repository has
never had real marketing data placed inside it; do not add data files
under the repository root without first confirming they match an ignored
pattern.
