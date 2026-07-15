"""Storage boundary for source observations (occurrence/location).

Only module allowed to write raw SQL against ``source_observations``.
See ``data_compass.domain.source`` for the identity model this table
implements: an observation is "this content was seen at this path,
under this source root, at this time" -- deliberately distinct from
content identity (``content_objects``) and from the archived bytes
(``archive_objects``).

History-preservation policy (see docs/SOURCE_CUSTODY.md "Identity model
scenarios"): a path's content changing over time is modeled as
superseding the *previous* observation (``is_current -> 0``) and
inserting a *new* row (``is_current = 1``), never as an in-place UPDATE
of the content-bearing fields of an existing row. ``update_confirmation``
is the one narrow exception: touching only the confirmation timestamp/run
of the *current* row when a re-scan finds the same content again
unchanged (see "idempotent re-scan" scenario) -- it never changes
``content_id`` or any other content-bearing field.
"""

from __future__ import annotations

import sqlite3

from data_compass.domain.source import FileClassification, ObservationOutcome, SourceObservation
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import parse_utc_iso

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 1000


def _row_to_observation(row: sqlite3.Row) -> SourceObservation:
    return SourceObservation(
        observation_id=row["observation_id"],
        source_root_id=row["source_root_id"],
        relative_path=row["relative_path"],
        filename=row["filename"],
        extension=row["extension"],
        file_classification=FileClassification(row["file_classification"]),
        content_id=row["content_id"],
        observed_size_bytes=row["observed_size_bytes"],
        observed_mtime=(
            parse_utc_iso(row["observed_mtime"]) if row["observed_mtime"] else None
        ),
        discovery_run_id=row["discovery_run_id"],
        discovered_at=parse_utc_iso(row["discovered_at"]),
        last_confirmed_at=parse_utc_iso(row["last_confirmed_at"]),
        last_confirmed_run_id=row["last_confirmed_run_id"],
        outcome=ObservationOutcome(row["outcome"]),
        failure_category=row["failure_category"],
        failure_code=row["failure_code"],
        failure_message=row["failure_message"],
        is_current=bool(row["is_current"]),
    )


class SourceObservationRepository:
    """SQLite-backed persistence for :class:`SourceObservation`."""

    def create(self, conn: sqlite3.Connection, observation: SourceObservation) -> None:
        conn.execute(
            """
            INSERT INTO source_observations (
                observation_id, source_root_id, relative_path, filename, extension,
                file_classification, content_id, observed_size_bytes, observed_mtime,
                discovery_run_id, discovered_at, last_confirmed_at, last_confirmed_run_id,
                outcome, failure_category, failure_code, failure_message, is_current
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                observation.observation_id,
                observation.source_root_id,
                observation.relative_path,
                observation.filename,
                observation.extension,
                observation.file_classification.value,
                observation.content_id,
                observation.observed_size_bytes,
                observation.observed_mtime.isoformat() if observation.observed_mtime else None,
                observation.discovery_run_id,
                observation.discovered_at.isoformat(),
                observation.last_confirmed_at.isoformat(),
                observation.last_confirmed_run_id,
                observation.outcome.value,
                observation.failure_category,
                observation.failure_code,
                observation.failure_message,
                1 if observation.is_current else 0,
            ),
        )

    def get(self, conn: sqlite3.Connection, observation_id: str) -> SourceObservation | None:
        row = conn.execute(
            "SELECT * FROM source_observations WHERE observation_id = ?;", (observation_id,)
        ).fetchone()
        return _row_to_observation(row) if row is not None else None

    def require(self, conn: sqlite3.Connection, observation_id: str) -> SourceObservation:
        observation = self.get(conn, observation_id)
        if observation is None:
            raise NotFoundError(
                f"No source observation found with observation_id={observation_id!r}.",
                details={"observation_id": observation_id},
            )
        return observation

    def get_current(
        self, conn: sqlite3.Connection, source_root_id: str, relative_path: str
    ) -> SourceObservation | None:
        """Return the current observation for a specific (root, path), if
        any. This is the lookup a scan performs before deciding whether a
        discovered file is new, unchanged, or changed."""
        row = conn.execute(
            """
            SELECT * FROM source_observations
            WHERE source_root_id = ? AND relative_path = ? AND is_current = 1;
            """,
            (source_root_id, relative_path),
        ).fetchone()
        return _row_to_observation(row) if row is not None else None

    def mark_not_current(self, conn: sqlite3.Connection, observation_id: str) -> None:
        """Supersede a previously-current observation. Never deletes the
        row -- history is preserved with ``is_current = 0``."""
        conn.execute(
            "UPDATE source_observations SET is_current = 0 WHERE observation_id = ?;",
            (observation_id,),
        )
        rows_changed = conn.execute("SELECT changes();").fetchone()[0]
        if rows_changed == 0:
            raise NotFoundError(
                f"No source observation found with observation_id={observation_id!r} "
                "to supersede.",
                details={"observation_id": observation_id},
            )

    def update_confirmation(
        self,
        conn: sqlite3.Connection,
        observation_id: str,
        *,
        last_confirmed_at: str,
        last_confirmed_run_id: str,
    ) -> None:
        """Touch only the confirmation timestamp/run of an existing
        (still-current) observation -- used for the idempotent re-scan
        case where a later run observes the exact same content at the
        exact same path again. Never touches content-bearing fields."""
        conn.execute(
            """
            UPDATE source_observations
            SET last_confirmed_at = ?, last_confirmed_run_id = ?
            WHERE observation_id = ?;
            """,
            (last_confirmed_at, last_confirmed_run_id, observation_id),
        )
        rows_changed = conn.execute("SELECT changes();").fetchone()[0]
        if rows_changed == 0:
            raise NotFoundError(
                f"No source observation found with observation_id={observation_id!r} "
                "to confirm.",
                details={"observation_id": observation_id},
            )

    def list_by_root(
        self,
        conn: sqlite3.Connection,
        source_root_id: str,
        *,
        current_only: bool = True,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[SourceObservation]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        current_clause = "AND is_current = 1" if current_only else ""
        rows = conn.execute(
            f"""
            SELECT * FROM source_observations
            WHERE source_root_id = ? {current_clause}
            ORDER BY relative_path ASC
            LIMIT ? OFFSET ?;
            """,
            (source_root_id, bounded_limit, offset),
        ).fetchall()
        return [_row_to_observation(row) for row in rows]

    def list_by_content_id(
        self, conn: sqlite3.Connection, content_id: str, *, limit: int = DEFAULT_LIST_LIMIT
    ) -> list[SourceObservation]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM source_observations
            WHERE content_id = ?
            ORDER BY discovered_at ASC
            LIMIT ?;
            """,
            (content_id, bounded_limit),
        ).fetchall()
        return [_row_to_observation(row) for row in rows]

    def list_by_run(
        self,
        conn: sqlite3.Connection,
        discovery_run_id: str,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[SourceObservation]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM source_observations
            WHERE discovery_run_id = ?
            ORDER BY relative_path ASC
            LIMIT ? OFFSET ?;
            """,
            (discovery_run_id, bounded_limit, offset),
        ).fetchall()
        return [_row_to_observation(row) for row in rows]

    def find_duplicate_content_ids(
        self, conn: sqlite3.Connection, *, limit: int = DEFAULT_LIST_LIMIT
    ) -> list[tuple[str, int]]:
        """Return ``(content_id, current_observation_count)`` pairs for
        content that is currently observed at more than one (source_root,
        path) location -- an indexed aggregate query, never a full table
        scan pulled into Python for comparison."""
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT content_id, COUNT(*) AS n
            FROM source_observations
            WHERE is_current = 1 AND content_id IS NOT NULL
            GROUP BY content_id
            HAVING COUNT(*) > 1
            ORDER BY n DESC
            LIMIT ?;
            """,
            (bounded_limit,),
        ).fetchall()
        return [(row["content_id"], row["n"]) for row in rows]


__all__ = ["SourceObservationRepository", "DEFAULT_LIST_LIMIT", "MAX_LIST_LIMIT"]
