"""Storage boundary for content objects (content identity).

Only module allowed to write raw SQL against ``content_objects``. See
``data_compass.domain.source`` for why content identity is modeled
separately from source occurrence/location.

Identifier policy (see docs/DECISIONS.md D9 and
``data_compass.identifiers``): ``content_id`` is a **deterministic**
identifier derived from ``(algorithm, digest)``, not a random one. This
means the same bytes always resolve to the same ``content_id`` without
needing a separate uniqueness check to avoid a race -- ``get_or_create``
can safely use ``INSERT OR IGNORE`` followed by a plain ``SELECT``.
"""

from __future__ import annotations

import sqlite3

from data_compass.domain.source import ContentObject
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import deterministic_id, parse_utc_iso, utcnow_iso

#: Namespace for deterministic content-object identifiers. See
#: docs/SOURCE_CUSTODY.md "Content identity" for why this must never
#: change once any real workspace has content objects persisted --
#: changing it would silently mint new IDs for already-known content.
CONTENT_ID_NAMESPACE = "data-compass-content-object"

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 1000


def compute_content_id(algorithm: str, digest: str) -> str:
    """Pure function: the stable content_id for a given fingerprint."""
    return deterministic_id(algorithm, digest, namespace=CONTENT_ID_NAMESPACE)


def _row_to_content_object(row: sqlite3.Row) -> ContentObject:
    return ContentObject(
        content_id=row["content_id"],
        algorithm=row["algorithm"],
        digest=row["digest"],
        size_bytes=row["size_bytes"],
        first_seen_at=parse_utc_iso(row["first_seen_at"]),
    )


class ContentObjectRepository:
    """SQLite-backed persistence for :class:`ContentObject`."""

    def get(self, conn: sqlite3.Connection, content_id: str) -> ContentObject | None:
        row = conn.execute(
            "SELECT * FROM content_objects WHERE content_id = ?;", (content_id,)
        ).fetchone()
        return _row_to_content_object(row) if row is not None else None

    def require(self, conn: sqlite3.Connection, content_id: str) -> ContentObject:
        content = self.get(conn, content_id)
        if content is None:
            raise NotFoundError(
                f"No content object found with content_id={content_id!r}.",
                details={"content_id": content_id},
            )
        return content

    def get_by_fingerprint(
        self, conn: sqlite3.Connection, algorithm: str, digest: str
    ) -> ContentObject | None:
        row = conn.execute(
            "SELECT * FROM content_objects WHERE algorithm = ? AND digest = ?;",
            (algorithm, digest),
        ).fetchone()
        return _row_to_content_object(row) if row is not None else None

    def get_or_create(
        self,
        conn: sqlite3.Connection,
        *,
        algorithm: str,
        digest: str,
        size_bytes: int,
    ) -> tuple[ContentObject, bool]:
        """Return the content object for this fingerprint, creating it if
        it does not already exist. Returns ``(content_object, created)``.

        Idempotent by construction: ``content_id`` is deterministic, so
        re-scanning the same bytes on a later run resolves to the same
        row rather than minting a duplicate (see module docstring).
        """
        content_id = compute_content_id(algorithm, digest)
        existing = self.get(conn, content_id)
        if existing is not None:
            return existing, False

        conn.execute(
            """
            INSERT OR IGNORE INTO content_objects (
                content_id, algorithm, digest, size_bytes, first_seen_at
            ) VALUES (?, ?, ?, ?, ?);
            """,
            (content_id, algorithm, digest, size_bytes, utcnow_iso()),
        )
        # Re-select rather than trust the just-built values: if two
        # concurrent operations raced (extremely unlikely for a
        # single-operator tool, but not ruled out by INSERT OR IGNORE
        # alone), this returns whichever row actually won, and `created`
        # is reported relative to what this call observed.
        return self.require(conn, content_id), True

    def list(
        self, conn: sqlite3.Connection, *, limit: int = DEFAULT_LIST_LIMIT, offset: int = 0
    ) -> list[ContentObject]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM content_objects
            ORDER BY first_seen_at ASC
            LIMIT ? OFFSET ?;
            """,
            (bounded_limit, offset),
        ).fetchall()
        return [_row_to_content_object(row) for row in rows]


__all__ = [
    "ContentObjectRepository",
    "compute_content_id",
    "CONTENT_ID_NAMESPACE",
    "DEFAULT_LIST_LIMIT",
    "MAX_LIST_LIMIT",
]
