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
