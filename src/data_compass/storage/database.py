"""SQLite-backed storage bootstrap for Data Compass.

Persistence decision (see docs/DECISIONS.md for full rationale): Phase 1
uses a single-file SQLite database stored inside the workspace at
``<workspace>/database/data_compass.db``.

Why SQLite for Phase 1:

- Zero-install, zero-server: matches the portability requirement that the
  application must run without any external service.
- A single file is trivially backed up (copy the file) and trivially moved
  between machines together with the rest of the workspace.
- ACID transactions and mature tooling are more than sufficient for the
  data volumes expected in Phase 1 (fragmented marketing spreadsheets, not
  web-scale data).
- Python's standard library ships a driver (``sqlite3``); no extra runtime
  dependency is required.

Known limitations that may require future migration:

- Limited concurrent-writer support. Phase 1 is a single-operator, mostly
  single-process tool, so this is acceptable for now.
- No native network access for multi-machine collaboration. If Data
  Compass later needs multi-user concurrent access, migrating to
  PostgreSQL is the anticipated path; the migration-based schema
  evolution approach here is chosen specifically so that transition is
  feasible without a full rewrite.

Migrations live as plain ``.sql`` files under
``data_compass/storage/migrations/`` and are applied in filename order,
tracked in the ``schema_migrations`` table so re-running is idempotent.

Database integrity baseline (Prompt 2, see docs/DECISIONS.md):

- ``PRAGMA foreign_keys = ON`` -- enforce declared foreign keys (e.g.
  audit_events.run_id -> processing_runs.run_id) rather than silently
  allowing dangling references.
- ``PRAGMA busy_timeout = 5000`` -- if a second connection briefly holds
  a write lock, wait up to 5s instead of failing immediately with
  "database is locked". Cheap insurance for a single-operator tool that
  may occasionally have two short-lived connections overlap (e.g. a CLI
  command and a concurrently-open inspection connection).
- Journal mode is left at SQLite's default (rollback journal / DELETE
  mode), *not* WAL. WAL would improve concurrent read/write throughput,
  but it also creates additional ``-wal``/``-shm`` files alongside the
  main database file, which would break the "the workspace database is
  one file you can copy to back it up" story from Prompt 1. Phase 1 does
  not have a concurrency workload that needs WAL; if that changes, this
  is the place to revisit it, with the backup/restore documentation
  updated in lockstep.
- ``PRAGMA synchronous = FULL`` (SQLite's default for rollback-journal
  mode) is kept explicit rather than silently relied upon, prioritizing
  durability over raw write throughput -- appropriate for a tool whose
  entire purpose is not losing the user's years of research.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

from data_compass.exceptions import StorageError
from data_compass.identifiers import new_id, utcnow_iso
from data_compass.logging import get_logger

logger = get_logger(__name__)

_APP_VERSION = "0.1.0"

#: Busy-wait timeout (milliseconds) before SQLite raises "database is
#: locked" on a contended write. See module docstring.
_BUSY_TIMEOUT_MS = 5000


def _migration_files() -> list[tuple[str, str]]:
    """Return (version, sql_text) pairs for every bundled migration, sorted
    by filename so they apply in a well-defined order."""
    package = "data_compass.storage.migrations"
    migrations: list[tuple[str, str]] = []
    try:
        migration_dir = resources.files(package)
    except ModuleNotFoundError as exc:  # pragma: no cover - defensive
        raise StorageError(f"Migration package not found: {package}") from exc

    for entry in sorted(migration_dir.iterdir(), key=lambda p: p.name):
        if entry.name.endswith(".sql"):
            version = entry.name.removesuffix(".sql")
            migrations.append((version, entry.read_text(encoding="utf-8")))
    return migrations


def latest_known_schema_version() -> str | None:
    """Return the version identifier of the newest bundled migration
    (independent of what has actually been applied to any given
    database). Used to report whether a workspace is up to date."""
    files = _migration_files()
    return files[-1][0] if files else None


def get_connection(database_file: Path) -> sqlite3.Connection:
    """Open a SQLite connection with sane, portable defaults.

    Creates the parent directory if necessary (the workspace layout should
    already have done this, but we do not assume callers always go through
    it). Applies the database integrity baseline documented above.
    """
    try:
        database_file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(database_file))
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS};")
        conn.execute("PRAGMA synchronous = FULL;")
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error as exc:
        raise StorageError(
            f"Could not open database at {database_file}",
            details={"path": str(database_file), "error": str(exc)},
        ) from exc


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transaction boundary for multi-step SQLite work.

    Transaction policy (see docs/DECISIONS.md and docs/ARCHITECTURE.md
    "Transaction policy" for the full write-up):

    - The **caller that owns the connection** (a repository or service
      method, never the CLI directly) owns the transaction boundary by
      wrapping its multi-step work in ``with transaction(conn):``.
    - On successful exit, the transaction is committed exactly once.
    - On any exception, the transaction is rolled back and the exception
      re-raised unchanged -- callers never see a partially-applied write.
    - Nesting is intentionally **not** supported: SQLite has no true
      nested transactions, and Python's ``sqlite3`` savepoint emulation
      adds complexity Phase 1 does not need. Calling code must structure
      a unit of work as one flat ``transaction()`` block. Composing two
      independently-transactional operations means giving them a shared
      connection and a single outer ``transaction()`` block, not nesting
      two ``transaction()`` calls.
    - This function never closes the connection; closing is the
      responsibility of whoever opened it (typically a service method),
      so a single connection can safely be used for several sequential
      transactions if needed.
    """
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def applied_migrations(conn: sqlite3.Connection) -> set[str]:
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations';"
    )
    if cursor.fetchone() is None:
        return set()
    rows = conn.execute("SELECT version FROM schema_migrations;").fetchall()
    return {row["version"] for row in rows}


def apply_migrations(conn: sqlite3.Connection) -> list[str]:
    """Apply any not-yet-applied migrations, in order. Returns the list of
    newly applied version identifiers. Safe to call repeatedly.

    Schema evolution policy (see docs/DECISIONS.md for the full
    write-up): migrations are ordered by filename, immutable once
    released (never edited after being applied by any real workspace),
    and applied transactionally -- either a migration's entire script and
    its ledger row commit together, or neither does. A failed migration
    raises :class:`StorageError` rather than being silently recorded as
    applied, so a broken upgrade cannot masquerade as a successful one.
    """
    already = applied_migrations(conn)
    newly_applied: list[str] = []

    for version, sql_text in _migration_files():
        if version in already:
            continue
        try:
            with transaction(conn):
                conn.executescript(sql_text)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) "
                    "VALUES (?, ?, ?);",
                    (version, utcnow_iso(), f"Applied migration {version}"),
                )
            newly_applied.append(version)
            logger.info("Applied database migration %s", version)
        except sqlite3.Error as exc:
            raise StorageError(
                f"Failed to apply migration {version}",
                details={"version": version, "error": str(exc)},
            ) from exc

    return newly_applied


def bootstrap_database(database_file: Path) -> sqlite3.Connection:
    """Open (creating if necessary) the workspace database and ensure the
    schema is fully migrated. Also records/updates workspace_info metadata.

    Returns an open connection; callers are responsible for closing it.
    """
    conn = get_connection(database_file)
    apply_migrations(conn)

    with transaction(conn):
        row = conn.execute("SELECT id FROM workspace_info LIMIT 1;").fetchone()
        now = utcnow_iso()
        if row is None:
            conn.execute(
                "INSERT INTO workspace_info (id, app_version, created_at, last_opened_at) "
                "VALUES (?, ?, ?, ?);",
                (new_id(), _APP_VERSION, now, now),
            )
        else:
            conn.execute(
                "UPDATE workspace_info SET last_opened_at = ?, app_version = ? WHERE id = ?;",
                (now, _APP_VERSION, row["id"]),
            )

    return conn


def database_status(database_file: Path) -> dict[str, object]:
    """Return a diagnostic snapshot of the database without mutating it."""
    if not database_file.exists():
        return {"exists": False, "path": str(database_file)}

    conn = get_connection(database_file)
    try:
        migrations = sorted(applied_migrations(conn))
        info_row = conn.execute(
            "SELECT * FROM workspace_info LIMIT 1;"
        ).fetchone()
        info = dict(info_row) if info_row is not None else None
        return {
            "exists": True,
            "path": str(database_file),
            "applied_migrations": migrations,
            "workspace_info": info,
        }
    finally:
        conn.close()


def database_health(database_file: Path) -> dict[str, object]:
    """Return a foundational health/status report for the database.

    Distinct from :func:`database_status`: this is the deeper diagnostic
    check (schema currency, integrity, foreign-key consistency) intended
    for the ``db health`` CLI command and machine-readable status, while
    ``database_status`` remains the lighter snapshot embedded in
    ``status``. Never returns confidential data -- only structural/
    diagnostic facts about the database itself.
    """
    if not database_file.exists():
        return {
            "exists": False,
            "ready": False,
            "path": str(database_file),
        }

    conn = get_connection(database_file)
    try:
        migrations = sorted(applied_migrations(conn))
        schema_version = migrations[-1] if migrations else None
        latest_known = latest_known_schema_version()

        integrity_row = conn.execute("PRAGMA quick_check;").fetchone()
        integrity_ok = bool(integrity_row) and integrity_row[0] == "ok"

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()

        return {
            "exists": True,
            "ready": True,
            "path": str(database_file),
            "schema_version": schema_version,
            "latest_known_schema_version": latest_known,
            "up_to_date": schema_version == latest_known,
            "applied_migrations": migrations,
            "integrity_check": "ok" if integrity_ok else "failed",
            "foreign_key_violations": len(fk_violations),
        }
    finally:
        conn.close()


__all__ = [
    "get_connection",
    "transaction",
    "apply_migrations",
    "applied_migrations",
    "bootstrap_database",
    "database_status",
    "database_health",
    "latest_known_schema_version",
]
