"""Storage boundary for source roots.

Only module allowed to write raw SQL against ``source_roots``. Mirrors
the design of ``runs_repository.py``: a concrete repository class, no
transaction/connection lifecycle management here (owned by the service
layer), bounded list operations only.

See docs/SOURCE_CUSTODY.md "Source location and portability model" for
why ``root_path`` is operational (current-machine access path) rather
than portable identity -- portable identity is ``source_root_id`` +
``label``.
"""

from __future__ import annotations

import json
import sqlite3

from data_compass.domain.source import SourceRoot
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import parse_utc_iso

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 1000


def _row_to_source_root(row: sqlite3.Row) -> SourceRoot:
    return SourceRoot(
        source_root_id=row["source_root_id"],
        label=row["label"],
        root_path=row["root_path"],
        created_at=parse_utc_iso(row["created_at"]),
        active=bool(row["active"]),
        metadata=json.loads(row["metadata_json"] or "{}"),
    )


class SourceRootRepository:
    """SQLite-backed persistence for :class:`SourceRoot`."""

    def create(self, conn: sqlite3.Connection, source_root: SourceRoot) -> None:
        conn.execute(
            """
            INSERT INTO source_roots (
                source_root_id, label, root_path, created_at, active, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?);
            """,
            (
                source_root.source_root_id,
                source_root.label,
                source_root.root_path,
                source_root.created_at.isoformat(),
                1 if source_root.active else 0,
                json.dumps(source_root.metadata),
            ),
        )

    def get(self, conn: sqlite3.Connection, source_root_id: str) -> SourceRoot | None:
        row = conn.execute(
            "SELECT * FROM source_roots WHERE source_root_id = ?;", (source_root_id,)
        ).fetchone()
        return _row_to_source_root(row) if row is not None else None

    def require(self, conn: sqlite3.Connection, source_root_id: str) -> SourceRoot:
        source_root = self.get(conn, source_root_id)
        if source_root is None:
            raise NotFoundError(
                f"No source root found with source_root_id={source_root_id!r}.",
                details={"source_root_id": source_root_id},
            )
        return source_root

    def get_by_label(self, conn: sqlite3.Connection, label: str) -> SourceRoot | None:
        row = conn.execute(
            "SELECT * FROM source_roots WHERE label = ?;", (label,)
        ).fetchone()
        return _row_to_source_root(row) if row is not None else None

    def list(
        self,
        conn: sqlite3.Connection,
        *,
        active_only: bool = False,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[SourceRoot]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        where = "WHERE active = 1" if active_only else ""
        rows = conn.execute(
            f"""
            SELECT * FROM source_roots
            {where}
            ORDER BY created_at ASC
            LIMIT ? OFFSET ?;
            """,
            (bounded_limit, offset),
        ).fetchall()
        return [_row_to_source_root(row) for row in rows]

    def list_active_root_paths(self, conn: sqlite3.Connection) -> list[str]:
        """Return every active source root's current access path.

        Used by workspace-overlap protection (a *new* registration must
        not equal/contain/be-contained-by an *existing active* source
        root, in addition to never overlapping the workspace itself).
        """
        rows = conn.execute("SELECT root_path FROM source_roots WHERE active = 1;").fetchall()
        return [row["root_path"] for row in rows]

    def set_active(self, conn: sqlite3.Connection, source_root_id: str, active: bool) -> None:
        conn.execute(
            "UPDATE source_roots SET active = ? WHERE source_root_id = ?;",
            (1 if active else 0, source_root_id),
        )
        rows_changed = conn.execute("SELECT changes();").fetchone()[0]
        if rows_changed == 0:
            raise NotFoundError(
                f"No source root found with source_root_id={source_root_id!r} to update.",
                details={"source_root_id": source_root_id},
            )


__all__ = ["SourceRootRepository", "DEFAULT_LIST_LIMIT", "MAX_LIST_LIMIT"]
