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
"""

from __future__ import annotations

import sqlite3
from importlib import resources
from pathlib import Path

from data_compass.exceptions import StorageError
from data_compass.identifiers import new_id, utcnow_iso
from data_compass.logging import get_logger

logger = get_logger(__name__)

_APP_VERSION = "0.1.0"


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


def get_connection(database_file: Path) -> sqlite3.Connection:
    """Open a SQLite connection with sane, portable defaults.

    Creates the parent directory if necessary (the workspace layout should
    already have done this, but we do not assume callers always go through
    it).
    """
    try:
        database_file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(database_file))
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error as exc:
        raise StorageError(
            f"Could not open database at {database_file}",
            details={"path": str(database_file), "error": str(exc)},
        ) from exc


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
    newly applied version identifiers. Safe to call repeatedly."""
    already = applied_migrations(conn)
    newly_applied: list[str] = []

    for version, sql_text in _migration_files():
        if version in already:
            continue
        try:
            with conn:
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

    with conn:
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


__all__ = [
    "get_connection",
    "apply_migrations",
    "applied_migrations",
    "bootstrap_database",
    "database_status",
]
