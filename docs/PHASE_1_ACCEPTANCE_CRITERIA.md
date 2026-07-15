# Phase 1 — Prompt 1 Acceptance Criteria

Restated from the Prompt 1 objective, with the actual result recorded.
See the final chat response for the authoritative PASS/FAIL table; this
file documents *what each criterion means* so future sessions can
re-verify it without needing the original prompt text.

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
| 19 | Configured quality checks pass | See Verification Results / Known Limitations (sandbox had no PyPI access for ruff/mypy; manual static checks substituted — documented honestly). |
| 20 | No later Phase 1 subsystem prematurely overbuilt | `domain/`, `services/`, `infra/` contain only placeholder docstrings, no models or logic. |
