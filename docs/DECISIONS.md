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
