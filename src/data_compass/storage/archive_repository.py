"""Storage boundary for archive objects (the archived-bytes record).

Only module allowed to write raw SQL against ``archive_objects``. Note
this table records *metadata about* an archived object (path within
``source_archive/``, fingerprint, status); the archived bytes themselves
never live in SQLite -- see ``data_compass.infra.archive_store`` for the
actual on-disk copy/verify logic this repository's rows describe.
"""

from __future__ import annotations

import sqlite3

from data_compass.domain.source import ArchiveObject, ArchiveStatus
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import deterministic_id, parse_utc_iso

#: Namespace for deterministic archive-object identifiers, derived from
#: the owning content_id -- at most one archive object per content
#: object (see migration 0003's unique index), so the ID can be derived
#: rather than randomly generated.
ARCHIVE_ID_NAMESPACE = "data-compass-archive-object"

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 1000


def compute_archive_id(content_id: str) -> str:
    """Pure function: the stable archive_id for a given content_id."""
    return deterministic_id(content_id, namespace=ARCHIVE_ID_NAMESPACE)


def _row_to_archive_object(row: sqlite3.Row) -> ArchiveObject:
    return ArchiveObject(
        archive_id=row["archive_id"],
        content_id=row["content_id"],
        archive_relative_path=row["archive_relative_path"],
        algorithm=row["algorithm"],
        digest=row["digest"],
        size_bytes=row["size_bytes"],
        status=ArchiveStatus(row["status"]),
        archived_at=parse_utc_iso(row["archived_at"]),
        last_verified_at=(
            parse_utc_iso(row["last_verified_at"]) if row["last_verified_at"] else None
        ),
    )


class ArchiveObjectRepository:
    """SQLite-backed persistence for :class:`ArchiveObject`."""

    def create(self, conn: sqlite3.Connection, archive: ArchiveObject) -> None:
        conn.execute(
            """
            INSERT INTO archive_objects (
                archive_id, content_id, archive_relative_path, algorithm, digest,
                size_bytes, status, archived_at, last_verified_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                archive.archive_id,
                archive.content_id,
                archive.archive_relative_path,
                archive.algorithm,
                archive.digest,
                archive.size_bytes,
                archive.status.value,
                archive.archived_at.isoformat(),
                archive.last_verified_at.isoformat() if archive.last_verified_at else None,
            ),
        )

    def get(self, conn: sqlite3.Connection, archive_id: str) -> ArchiveObject | None:
        row = conn.execute(
            "SELECT * FROM archive_objects WHERE archive_id = ?;", (archive_id,)
        ).fetchone()
        return _row_to_archive_object(row) if row is not None else None

    def require(self, conn: sqlite3.Connection, archive_id: str) -> ArchiveObject:
        archive = self.get(conn, archive_id)
        if archive is None:
            raise NotFoundError(
                f"No archive object found with archive_id={archive_id!r}.",
                details={"archive_id": archive_id},
            )
        return archive

    def get_by_content_id(
        self, conn: sqlite3.Connection, content_id: str
    ) -> ArchiveObject | None:
        row = conn.execute(
            "SELECT * FROM archive_objects WHERE content_id = ?;", (content_id,)
        ).fetchone()
        return _row_to_archive_object(row) if row is not None else None

    def update_status(
        self,
        conn: sqlite3.Connection,
        archive_id: str,
        *,
        status: ArchiveStatus,
        last_verified_at: str,
    ) -> None:
        conn.execute(
            """
            UPDATE archive_objects SET status = ?, last_verified_at = ?
            WHERE archive_id = ?;
            """,
            (status.value, last_verified_at, archive_id),
        )
        rows_changed = conn.execute("SELECT changes();").fetchone()[0]
        if rows_changed == 0:
            raise NotFoundError(
                f"No archive object found with archive_id={archive_id!r} to update.",
                details={"archive_id": archive_id},
            )

    def list(
        self,
        conn: sqlite3.Connection,
        *,
        status: ArchiveStatus | None = None,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[ArchiveObject]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        where = "WHERE status = ?" if status is not None else ""
        params: tuple = (status.value,) if status is not None else ()
        rows = conn.execute(
            f"""
            SELECT * FROM archive_objects
            {where}
            ORDER BY archived_at ASC
            LIMIT ? OFFSET ?;
            """,
            (*params, bounded_limit, offset),
        ).fetchall()
        return [_row_to_archive_object(row) for row in rows]


__all__ = [
    "ArchiveObjectRepository",
    "compute_archive_id",
    "ARCHIVE_ID_NAMESPACE",
    "DEFAULT_LIST_LIMIT",
    "MAX_LIST_LIMIT",
]
