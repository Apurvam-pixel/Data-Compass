# Phase 1 Acceptance Criteria

Restated from each prompt's objective, with the actual result recorded.
See the final chat response for each prompt's authoritative PASS/FAIL
table; this file documents *what each criterion means* so future
sessions can re-verify it without needing the original prompt text. One
section per completed prompt, oldest first.

# Prompt 1 Acceptance Criteria

| # | Criterion | How to re-verify |
|---|---|---|
| 1 | Coherent professional repository structure | Inspect the tree under the repo root; compare against `docs/ARCHITECTURE.md`. |
| 2 | Project is installable | `pip install .` (or `-e .`) from a clean environment with network access to PyPI (only needed for the build backend if not already present; zero runtime deps otherwise). |
| 3 | Minimal runnable application bootstrap exists | `python -m data_compass.cli.main version` / `init` / `status`. |
| 4 | Test suite runs successfully | `python -m unittest discover -s tests` (zero deps) or `pytest`. |
| 5 | Configuration is portable | `tests/unit/test_config.py`, `tests/integration/test_portability.py`. |
| 6 | No machine-specific absolute paths embedded in application logic | `grep -rnE "C:\\\\|/home/[a-z]+/|/Users/[A-Za-z]+/|D:\\\\" src/` returns nothing. |
| 7 | Multiple workspace roots tested successfully | `tests/integration/test_portability.py::test_application_initializes_against_multiple_independent_roots`. |
| 8 | Real datasets excluded from Git by default | Inspect `.gitignore`. |
| 9 | Secrets excluded from Git by default | Inspect `.gitignore` (`.env`, `*.key`, `*.pem`, `secrets.toml`, etc.). |
| 10 | Application code separated from data workspace | `docs/ARCHITECTURE.md` "Two-part system" section; `WorkspaceLayout` never resolves inside the repo. |
| 11 | System does not require GitHub to run | No code path imports/calls a GitHub API or assumes a remote exists. |
| 12 | System does not require Claude Code to run | No code path depends on any Claude/Anthropic-specific tool or service. |
| 13 | Persistence choice documented and minimally bootstrapped | `docs/DECISIONS.md` D1; `src/data_compass/storage/`. |
| 14 | Logging and basic exception conventions exist | `src/data_compass/logging/`, `src/data_compass/exceptions/`. |
| 15 | Project-memory documentation meaningful and complete | `CLAUDE.md` + all files under `docs/`. |
| 16 | 22-prompt roadmap documented | `docs/PHASE_1_ROADMAP.md`. |
| 17 | Portability and recovery architecture documented | `docs/PORTABILITY_AND_RECOVERY.md`. |
| 18 | All tests pass | See Verification Results in the final chat response. |
| 19 | Offline quality baseline passes (see "Quality Baseline" section below) | `python -m py_compile` / `python -m compileall` over `src/` and `tests/`; AST-parse-based unused-import scan; line-length scan (<=100 cols). All re-run and re-verified during the Prompt 1 repair pass (2026-07-15). |
| 20 | No later Phase 1 subsystem prematurely overbuilt | `domain/`, `services/`, `infra/` contain only placeholder docstrings, no models or logic. |

## Quality Baseline (accepted wording, revised during repair pass)

`pyproject.toml` declares `pytest`, `ruff`, and `mypy` as optional `dev`
extras. As of this writing, **neither the original Prompt 1 build nor the
subsequent repair/verification pass has had PyPI access** in the sandbox
used to develop Data Compass — confirmed again during the repair pass via
a direct HTTPS probe (`403` from the outbound proxy) and a `pip install`
attempt (no matching distribution found, no cached wheel available).

Criterion 19 is therefore formally accepted against the following
**offline quality baseline**, not against ruff/mypy/pytest, because those
tools have never actually been executed in this environment and it would
be inaccurate to claim they passed:

- `python3 -m py_compile <every .py file>` — confirms every file parses
  and compiles under the target Python version.
- `python3 -m compileall -q src tests` — same check, repo-wide.
- A small AST-based script that parses every file and flags (a) imported
  names that appear nowhere else in the file (unused-import proxy) and
  (b) lines exceeding 100 columns (matching the `ruff` line-length
  setting already configured in `pyproject.toml`, so the configured
  target is honored even though the tool itself did not run).
- `python -m unittest discover -s tests` passing in full (criterion 18)
  is also part of the practical quality signal for this prompt.

This baseline is the **actual accepted Prompt 1 quality gate**. If a
future session has real PyPI/network access, it should run `ruff check
.`, `ruff format --check .`, and `mypy src` for real, record the exact
output in `docs/IMPLEMENTATION_LEDGER.md`, and only then may this
document be updated to say those tools passed. Until that happens, no
document in this repository should claim ruff/mypy/pytest were run
successfully — only that the offline baseline above was.

# Prompt 2 Acceptance Criteria

| # | Criterion | How to re-verify |
|---|---|---|
| 1 | Prompt 1 functionality remains working | `tests/unit/test_cli.py`, `tests/unit/test_config.py`, etc. all still pass. |
| 2 | Existing workspaces upgrade safely through additive migrations | `tests/integration/test_migrations.py::TestPromptOneToPromptTwoUpgrade`. |
| 3 | Fresh workspaces initialize to the latest schema | `tests/integration/test_migrations.py::TestFreshDatabaseMigration`. |
| 4 | Processing runs have a clear, persisted model | `data_compass.domain.runs.ProcessingRun`; `src/data_compass/storage/migrations/0002_processing_runs.sql`. |
| 5 | Run lifecycle transitions are centralized and validated | `data_compass.domain.runs.validate_transition`; `tests/unit/test_domain_runs.py`. |
| 6 | Invalid lifecycle transitions are rejected | `tests/unit/test_domain_runs.py::TestInvalidTransitions`. |
| 7 | Failures can be recorded durably and safely | `data_compass.domain.runs.FailureInfo`/`FailureCategory`; `tests/unit/test_run_service.py::test_fail_run_records_failure_info`. |
| 8 | A transaction policy exists, is implemented, and is tested | `data_compass.storage.database.transaction`; `tests/unit/test_transactions.py`. |
| 9 | Successful multi-step transactions commit | `tests/unit/test_transactions.py::test_successful_multi_step_work_commits`. |
| 10 | Failed multi-step transactions roll back | `tests/unit/test_transactions.py::test_failed_multi_step_work_rolls_back_entirely` and `test_partial_failure_does_not_leave_first_insert_orphaned`. |
| 11 | Persisted timestamps use a documented UTC policy | `docs/ARCHITECTURE.md` "Timestamp policy"; `data_compass.identifiers`. |
| 12 | Timestamp behavior is tested | `tests/unit/test_identifiers.py::TestTimestampRoundTrip`. |
| 13 | Identifier policy is documented and consistent | `docs/ARCHITECTURE.md` "Identifier policy"; `docs/DECISIONS.md` D9. |
| 14 | A minimal append-oriented audit-event foundation exists | `data_compass.domain.audit.AuditEvent`; `data_compass.storage.audit_repository.AuditEventRepository`. |
| 15 | Audit events are clearly distinguished from future provenance/evidence | `data_compass.domain.audit` module docstring; `docs/DATA_INVARIANTS.md` #9; `docs/CAPABILITY_BOUNDARIES.md`. |
| 16 | Storage boundaries prevent arbitrary SQL from spreading through domain/application code | `RunRepository`/`AuditEventRepository` are the only modules with SQL for these tables; `docs/DECISIONS.md` D7. |
| 17 | Application services/use cases enforce current domain rules | `data_compass.services.RunService`; CLI never imports storage directly. |
| 18 | Future subsystem capability boundaries are explicitly documented | `docs/CAPABILITY_BOUNDARIES.md`. |
| 19 | Migration policy is documented and tested | `docs/ARCHITECTURE.md` "Schema evolution policy"; `docs/DECISIONS.md`; `tests/integration/test_migrations.py`. |
| 20 | Prompt 1 → Prompt 2 schema upgrade is tested | `tests/integration/test_migrations.py::TestPromptOneToPromptTwoUpgrade`. |
| 21 | Migration idempotence is tested | `tests/integration/test_migrations.py::TestMigrationIdempotence`. |
| 22 | Database health/status can be inspected | `data_compass.storage.database_health`; `data-compass db health`. |
| 23 | Machine-readable operational status exists | `data-compass status` (extended with `run_summary`, migration/schema info). |
| 24 | CLI additions use service boundaries | `src/data_compass/cli/main.py` `run`/`db` commands call `RunService`/`database_health` only. |
| 25 | Portability remains intact | `tests/integration/test_portability.py` (unchanged, still passing); no new machine-specific paths added. |
| 26 | No GitHub runtime dependency exists | No code path added in Prompt 2 imports/calls a GitHub API. |
| 27 | No internet runtime dependency exists | All Prompt 2 code uses only the standard library. |
| 28 | No confidential dataset, database, credential, or secret is tracked by Git | Tracked-file audit in the final chat response. |
| 29 | All automated tests pass | See Verification Results in the final chat response. |
| 30 | The configured offline quality baseline passes | Same offline baseline defined under Prompt 1's "Quality Baseline" section, re-run for Prompt 2's new files. |
| 31 | Documentation accurately reflects the implementation | `docs/ARCHITECTURE.md`, `docs/DATA_INVARIANTS.md`, `docs/DECISIONS.md`, `docs/DOMAIN_VOCABULARY.md`, `docs/CAPABILITY_BOUNDARIES.md`. |
| 32 | The implementation ledger records Prompt 2 only after mandatory criteria pass | `docs/IMPLEMENTATION_LEDGER.md`. |
| 33 | Prompt 3 has not been prematurely implemented | No source-file discovery, fingerprinting, archive copying, workbook parsing, or ingestion code exists anywhere in `src/`. |

# Prompt 3 Acceptance Criteria

| # | Criterion | How to re-verify |
|---|---|---|
| 1 | Prompts 1 and 2 functionality remain working | `tests/unit/test_cli.py`, `test_cli_runs.py`, `test_run_service.py`, etc. all still pass. |
| 2 | Source roots can be registered explicitly | `SourceRootService.register()`; `data-compass source-root register`. No arbitrary drive crawling exists anywhere. |
| 3 | Source roots are represented portably | `SourceRoot.root_path` documented/implemented as current-machine access path, not identity; `docs/SOURCE_CUSTODY.md` "Source location and portability model". |
| 4 | Recursive discovery works | `data_compass.infra.discovery.discover()`; `tests/unit/test_discovery.py`. |
| 5 | Workspace self-ingestion is prevented | `SourceRootService.register()` overlap check + `discover(excluded_absolute_paths=...)`; `tests/unit/test_source_root_service.py::TestWorkspaceOverlapProtection` (all 4 mandated scenarios). |
| 6 | Source files are never modified | `archive_store.store()` only ever opens source files for reading; no rename/move/delete of source paths anywhere in `infra/discovery.py` or `infra/fingerprint.py`; asserted directly in `test_source_scan_service.py::test_scan_never_modifies_source_file_bytes`. |
| 7 | Fingerprinting is cryptographic and streaming | `data_compass.infra.fingerprint.compute_fingerprint()`; `tests/unit/test_fingerprint.py`. |
| 8 | File-change-during-observation is handled safely | Before/after stat comparison raises `UnstableFileError`; `test_fingerprint.py::test_file_changing_size_during_read_raises_unstable_file_error`. |
| 9 | Content identity is separate from source occurrence/location | `ContentObject` vs. `SourceObservation`, distinct tables and repositories; `docs/SOURCE_CUSTODY.md`. |
| 10 | Exact duplicate content is detected | `SourceObservationRepository.find_duplicate_content_ids`; `data-compass registry duplicates`; scenario A test. |
| 11 | Same filename with different bytes remains distinct | Scenario B test (`test_scenario_b_same_filename_different_bytes_are_distinct_content`). |
| 12 | Same path with changed bytes preserves history | Scenario C test; `is_current` flag, never an in-place content rewrite. |
| 13 | Renamed/moved identical content is recognized as shared content | Scenario D test; content-addressed archive dedup. |
| 14 | Re-scanning unchanged data is idempotent | Scenario E test; `SourceScanService` idempotent-rescan tests. |
| 15 | Original relative path and filename are preserved | `SourceObservation.relative_path` / `.filename`; discovery preserves POSIX-relative paths and Unicode filenames exactly. |
| 16 | Machine-specific absolute paths are not used as canonical content identity | `content_id`/`archive_id` are digest-derived; portability tests confirm identical digests across different simulated machine paths. |
| 17 | Archive copies are created by copying, never moving | `archive_store.store()` uses `shutil.copyfileobj` + `os.replace()` on a temp file; source file handle is opened read-only and never touched again. |
| 18 | Archive layout is collision-safe | Content-addressed path derived from verified digest; mismatched existing destination raises `ArchiveIntegrityError` rather than overwriting. |
| 19 | Identical content can reuse one archive object | `store()` reuse path; `archived_reused` counter; `test_archive_store.py::test_storing_identical_content_again_is_reused_not_recopied`. |
| 20 | Archive writes use safe temporary/finalization behavior | Temp file in same shard directory + `os.replace()` atomic rename; temp file cleaned up on any failure. |
| 21 | Archive objects are fingerprint-verified | `verify_archive_object()` recomputes the digest by default; `archive verify` CLI command. |
| 22 | Archive corruption can be detected | `test_archive_store.py::test_verify_detects_same_size_different_bytes_corruption` / `test_verify_detects_size_mismatch_corruption`. |
| 23 | Partial archive artifacts are not mistaken for valid objects | Temp files use a `.tmp-<random>` prefix and are never referenced by any repository row until `os.replace()` succeeds; `test_no_leftover_temp_files_after_successful_store`. |
| 24 | Source registry is persisted through additive migrations | `0003_source_registry.sql`; does not modify `0001_initial.sql`/`0002_processing_runs.sql`. |
| 25 | Prompt 2 → Prompt 3 migration is tested | `tests/integration/test_migrations.py::TestPromptTwoToPromptThreeUpgrade`. |
| 26 | Fresh database initialization is tested | `TestFreshDatabaseMigration::test_fresh_database_has_source_registry_tables`. |
| 27 | Migration idempotence remains intact | `TestMigrationIdempotence` (unchanged, still passing; new migration included in the idempotence check). |
| 28 | Source scanning integrates with processing runs | `SourceScanService.scan()` creates/starts/completes-or-fails a `source_scan` `ProcessingRun` via `RunService`. |
| 29 | Run counters provide useful operational summaries | `ScanResult.counters` / `run.summary`: candidate_data, unsupported, registered, reconfirmed, superseded, unstable, failed, archived_new, archived_reused, directories_visited, directories_skipped_excluded, ignored. |
| 30 | Isolated file failures can produce warnings without silent loss | `FAILED`/`UNSTABLE` observations recorded, run completes `COMPLETED_WITH_WARNINGS`; `test_source_scan_service.py::TestFailureAndWarningPolicy`. |
| 31 | Integrity-threatening failures fail safely | `ArchiveIntegrityError` aborts the scan and fails the run (`FailureCategory.INTERNAL`); re-raised to the caller. |
| 32 | Audit events are recorded at sensible granularity | Exactly one `source_scan_summary` event per scan, never one per file; `docs/DECISIONS.md` D15. |
| 33 | CLI supports source-root management | `source-root register\|list\|show\|deactivate\|reactivate`. |
| 34 | CLI supports scanning | `scan --source-root ID [--no-archive]`. |
| 35 | CLI supports registry inspection | `registry list\|show`. |
| 36 | CLI supports exact-duplicate reporting | `registry duplicates`. |
| 37 | CLI supports archive verification | `archive verify --content-id ID`. |
| 38 | Machine-readable JSON output is available where appropriate | Every new CLI command prints JSON via `json.dumps(..., indent=2, default=str)`, consistent with Prompt 2's CLI. |
| 39 | A portable source manifest can be exported | `ManifestService.export_to_file()`; `manifest export --output PATH`. |
| 40 | List/query operations are bounded by default | Every repository `list`/`list_by_*` method has a `DEFAULT_LIST_LIMIT`/`MAX_LIST_LIMIT` pair, mirroring Prompt 2's `RunRepository`/`AuditEventRepository` pattern. |
| 41 | Large files are processed with bounded-memory hashing/copying | `compute_fingerprint()` and `archive_store.store()` both stream in fixed-size chunks (1 MiB); `test_fingerprint.py::test_chunked_hashing_matches_whole_file_hash_for_large_content`. |
| 42 | No real user data is required for tests | Every Prompt 3 test uses `tempfile.TemporaryDirectory()` and synthetic bytes/filenames only. |
| 43 | Portability remains intact | `tests/integration/test_portability.py` (original 3 tests unchanged, still passing) plus new `TestSourceCustodyPortability`. |
| 44 | No GitHub runtime dependency exists | No code path added in Prompt 3 imports/calls a GitHub API. |
| 45 | No internet runtime dependency exists | All Prompt 3 code uses only the standard library (`hashlib`, `os`, `shutil`, `pathlib`, `sqlite3`, `json`, `uuid`). |
| 46 | No confidential dataset, active database, credential, or secret is tracked by Git | Tracked-file audit in the final chat response. |
| 47 | All automated tests pass | See Verification Results in the final chat response — 224 tests. |
| 48 | The configured offline quality baseline passes | Same offline baseline as Prompts 1-2, re-run for every Prompt 3 file plus a full-repository re-scan; 0 long lines, 0 genuinely-unused imports after fixes. |
| 49 | Documentation accurately reflects the implementation | `docs/SOURCE_CUSTODY.md` (new), plus updates to `README.md`, `docs/ARCHITECTURE.md`, `docs/DATA_INVARIANTS.md`, `docs/DECISIONS.md`, `docs/DOMAIN_VOCABULARY.md`, `docs/CAPABILITY_BOUNDARIES.md`, `docs/PORTABILITY_AND_RECOVERY.md`. |
| 50 | The implementation ledger records Prompt 3 only after mandatory criteria pass | `docs/IMPLEMENTATION_LEDGER.md`. |
| 51 | Prompt 4 has not been prematurely implemented | No workbook-opening, sheet-enumeration, header-detection, or schema-mapping code exists anywhere in `src/`. |

# Prompt 4 Acceptance Criteria

| # | Criterion | How to re-verify |
|---|---|---|
| 1 | Prompts 1-3 functionality remain working | Full Prompt 1-3 unit/integration suites still pass unchanged. |
| 2 | Physical file format is identified independent of file extension | `data_compass.infra.format_detection.identify_format()` reads magic bytes/ZIP central directory, never trusts the declared extension alone; `tests/unit/test_format_detection.py`. |
| 3 | Valid OOXML workbooks are recognized | `TestValidOoxml`; `.xlsx`/`.xlsm` with correct `[Content_Types].xml` and `xl/workbook.xml` classify as supported. |
| 4 | Extension/content mismatches are detected, not silently trusted | `TestExtensionMismatch`; a `.xlsx`-named file that is actually a plain ZIP or CSV is classified by its real content. |
| 5 | Legacy `.xls` (OLE/CFB) is recognized as a distinct, explicitly unsupported category | OLE/CFB signature check; `DetectedFormat.LEGACY_XLS`; never mis-parsed as OOXML. |
| 6 | Possibly-encrypted OOXML is distinguished from legacy `.xls` | Declared-extension + OLE-signature heuristic documented as a heuristic, not forensic certainty; `docs/WORKBOOK_PROFILING.md` "Format support matrix". |
| 7 | Malformed/non-ZIP/non-OOXML input fails safely, never raises an unhandled exception | `TestMalformedAndUnsupported`; always returns a `FormatDetectionResult`, never propagates a raw parser exception to the caller. |
| 8 | CSV/delimited text is recognized and explicitly deferred, not silently mis-profiled as a workbook | `DetectedFormat.DELIMITED_TEXT`; `ProfileStatus.DEFERRED`; `docs/WORKBOOK_PROFILING.md` "CSV policy (deferred)". |
| 9 | A declared-size ZIP-bomb pre-check exists | `data_compass.infra.zip_safety.check_archive_safety()`; rejects central-directory-declared sizes beyond configured limits before any decompression. |
| 10 | An actual-bytes-read ZIP-bomb defense exists independent of declared size | `BoundedReader`; enforces a hard cap on real decompressed bytes read, defending against a lying/absent declared size. |
| 11 | ZIP safety limits are configurable, not hardcoded to one value | `DEFAULT_ZIP_SAFETY_LIMITS` is a parameter of `read_ooxml_structure()`/`identify_format()`, not a module-level constant baked into the parsing logic. |
| 12 | ZIP safety is exercised by both format detection and structural reading | `TestZipSafetyIntegration` (format_detection); `TestZipSafetyEnforcedDuringRead` (ooxml_reader). |
| 13 | The OOXML reader uses only the standard library | `data_compass.infra.ooxml_reader` imports only `zipfile` and `xml.etree.ElementTree`; no `openpyxl` import anywhere in `src/`; `docs/DECISIONS.md` D16. |
| 14 | XML parsing is bounded-memory (streaming), not whole-document DOM | `ET.iterparse` with per-element `.clear()` on a `_CLEAR_ON_END` frozenset; no `ET.parse()`/full-tree load of worksheet XML anywhere. |
| 15 | Workbook-level structural facts are captured | `WorkbookStructure`: sheet_count, visible/hidden/very_hidden_sheet_count, defined_name_count, external_link_count, has_macros, workbook_protected, calc_mode, date_system. |
| 16 | Worksheet-level structural facts are captured | `WorksheetStructure`: sheet_index/name/visibility, reported and observed dimensions, non_empty_cell_count, populated_row_count, merged_range_count, formula_cell_count, hyperlink_count, comment_count, hidden_row/column_count. |
| 17 | Reported and observed worksheet dimensions are computed from disjoint sources | Reported comes only from the `<dimension>` element; observed comes only from actually-populated `<c>` cells; `docs/DECISIONS.md` D19. |
| 18 | An empty `<row>` shell never inflates the observed bounds | `test_observed_bounds_come_only_from_actual_populated_cells` in `test_ooxml_reader.py`, which pins the D19 bug fix. |
| 19 | Macros are never executed, only detected | `has_macros` is a boolean presence check (`xl/vbaProject.bin` / macro-enabled content type), never a VBA interpreter; `docs/DATA_INVARIANTS.md` #14. |
| 20 | Formulas are never evaluated | `formula_cell_count` counts `<f>` elements; no formula engine exists anywhere in `src/`. |
| 21 | Hyperlinks and external links are never followed | `hyperlink_count`/`external_link_count` are structural counts only; no network or filesystem access triggered by their presence. |
| 22 | Per-sheet failures are isolated, not fatal to the whole workbook read | Missing rels/target or malformed single-sheet XML produces an empty/placeholder `WorksheetStructure` with a warning, not an aborted read; `TestSafeFailureHandling`. |
| 23 | Profiler identity is deterministic and extends the existing ID pattern | `compute_workbook_profile_id(content_id, profiler_name, profiler_version)`; `docs/DECISIONS.md` D17 (extends D12). |
| 24 | Re-profiling the same content under the same profiler identity is idempotent | `WorkbookProfileRepository.upsert()` (`INSERT ... ON CONFLICT DO UPDATE`); `TestIdempotentReprofiling`. |
| 25 | Re-profiling replaces child rows wholesale rather than accumulating duplicates | `WorksheetProfileRepository.replace_all_for_workbook()` / `ProfileWarningRepository.replace_all_for_workbook()` (delete-then-reinsert). |
| 26 | A `FAILED` profile always carries a diagnostic warning and non-zero error count | `_status_for_unsupported()` fix; `docs/DECISIONS.md` D18; `test_invalid_zip_is_failed`. |
| 27 | Every `ProfileStatus` value has clear, non-overlapping semantics | `docs/WORKBOOK_PROFILING.md` "Profile status model" documents all 7 values (including `UNSUPPORTED`, `BLOCKED_ENCRYPTED`, `DEFERRED`) with no ambiguity between them. |
| 28 | Profiling always reads from the immutable archive, never a source root's current location | `WorkbookProfilingService._profile_one()` requires an `ArchiveObject`, raises `ValidationError` if none exists; never opens a `SourceObservation`'s live path. |
| 29 | Single-content profiling integrates with processing runs | `profile_content()` creates/starts/completes-or-fails a `workbook_profiling` `ProcessingRun`. |
| 30 | Bounded batch profiling exists and integrates with processing runs | `profile_pending(limit=...)` wraps a `workbook_profiling_batch` run; `list_unprofiled_content_ids()` bounds the batch size. |
| 31 | One bad/unsupported workbook never aborts a batch | `TestBoundedBatchProfiling`; per-item `ValidationError` is caught and counted, not re-raised out of the batch loop; mirrors Prompt 3's isolated-failure policy (D14). |
| 32 | Audit events are recorded at sensible granularity | `workbook_profiled` per single-content call; `workbook_profiling_batch_summary` once per batch, never once per worksheet. |
| 33 | Structural profiling is persisted through additive migrations | `0004_workbook_profiles.sql`; does not modify `0001_initial.sql`/`0002_processing_runs.sql`/`0003_source_registry.sql`. |
| 34 | Prompt 3 → Prompt 4 migration is tested | `tests/integration/test_migrations.py::TestPromptThreeToPromptFourUpgrade`. |
| 35 | Pre-existing migration tests remain accurate after a new migration is added | `TestPromptOneToPromptTwoUpgrade`/`TestPromptTwoToPromptThreeUpgrade` updated to compare against `_migration_files()` dynamically rather than hardcoded literal lists. |
| 36 | Migration idempotence remains intact | `TestMigrationIdempotence` (unchanged, still passing; new migration included in the idempotence check). |
| 37 | No cell business content (actual values) is ever persisted by the profiler | `WorksheetProfile` fields are exclusively structural counts/booleans/dimensions; verified by schema review of `0004_workbook_profiles.sql` and `WorksheetProfile` dataclass. |
| 38 | CLI supports single-content and batch profiling | `profile content --content-id ID`; `profile pending [--limit N]`. |
| 39 | CLI supports profile inspection | `profile list [--status S] [--limit N]`; `profile show WORKBOOK_PROFILE_ID`; `profile worksheets WORKBOOK_PROFILE_ID`; `profile warnings WORKBOOK_PROFILE_ID`. |
| 40 | CLI supports portable profile export | `profile export --output PATH [--status S]`. |
| 41 | Machine-readable JSON output is available where appropriate | Every new CLI command prints JSON via `json.dumps(..., indent=2, default=str)`, consistent with Prompts 2-3's CLI. |
| 42 | List/query operations are bounded by default | `WorkbookProfileRepository.list()` has a `DEFAULT_LIST_LIMIT`/`MAX_LIST_LIMIT` pair, mirroring the Prompt 2/3 repository pattern. |
| 43 | A portable structural-profile export excludes machine-specific paths | `ProfileExportService`; `test_profile_export_excludes_machine_specific_paths`. |
| 44 | Synthetic OOXML fixtures are used for testing, no real workbook files are checked in | `tests/fixtures/ooxml_builder.py` builds workbook bytes programmatically; no `.xlsx` binary fixture files exist in the repository. |
| 45 | No real user data is required for tests | Every Prompt 4 test uses synthetic bytes built by `ooxml_builder.py` or inline byte literals. |
| 46 | Portability remains intact | `tests/integration/test_portability.py::TestWorkbookProfilingPortability` (2 new tests) plus all prior portability tests unchanged, still passing. |
| 47 | No GitHub runtime dependency exists | No code path added in Prompt 4 imports/calls a GitHub API. |
| 48 | No internet runtime dependency exists | All Prompt 4 code uses only the standard library (`zipfile`, `xml.etree.ElementTree`, `sqlite3`, `json`). |
| 49 | No confidential dataset, active database, credential, or secret is tracked by Git | Tracked-file audit in the final chat response. |
| 50 | All automated tests pass | See Verification Results in the final chat response — 319 tests (301 unit + 18 integration). |
| 51 | The configured offline quality baseline passes | Same offline baseline as Prompts 1-3, re-run for every Prompt 4 file plus a full-repository re-scan. |
| 52 | Documentation accurately reflects the implementation | `docs/WORKBOOK_PROFILING.md` (new), plus updates to `README.md`, `docs/ARCHITECTURE.md`, `docs/DATA_INVARIANTS.md`, `docs/DECISIONS.md`, `docs/DOMAIN_VOCABULARY.md`, `docs/CAPABILITY_BOUNDARIES.md`, `docs/PORTABILITY_AND_RECOVERY.md`. |
| 53 | The implementation ledger records Prompt 4 only after mandatory criteria pass | `docs/IMPLEMENTATION_LEDGER.md`. |
| 54 | Prompt 5 has not been prematurely implemented | No raw cell-content ingestion, encrypted-workbook unlocking, or schema-mapping code exists anywhere in `src/`; Prompt 4 is explicitly scoped as "Part 1" per `docs/PHASE_1_ROADMAP.md`. |

## Prompt 3 dry-run policy (evaluated, deferred)

A discovery-only "dry run" mode (traverse + classify + report counts,
without persisting content identities or archiving) was evaluated. A
*correct* implementation would need to duplicate a meaningful slice of
`SourceScanService`'s per-entry decision logic (new vs. reconfirmed vs.
superseded) purely for reporting purposes, without being allowed to
actually write anything -- which either means a second, parallel
decision path (a maintenance and correctness risk: the two paths could
drift) or a `dry_run` flag threaded through every persistence call in
`SourceScanService`, `SourceObservationRepository`, and
`ContentObjectRepository` (substantially complicating the already-tested
orchestration for a feature with no consumer yet). Per the Prompt 3
objective's explicit instruction ("If a clean implementation would
significantly complicate the subsystem, document deferral instead of
building a misleading mode"), this is deferred rather than
half-implemented. `discover()` itself is already side-effect-free and
can be called directly (as several tests do) to get discovery counts
without any registry mutation, which covers the most common "just tell
me what's there" need without a dedicated CLI flag.
