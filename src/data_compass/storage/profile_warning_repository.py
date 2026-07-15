"""Storage boundary for structural-profiling diagnostic warnings.

Only module allowed to write raw SQL against ``profile_warnings``. See
``data_compass.domain.profile.ProfileWarning`` for the framework-free
model -- deliberately mirrors the ``FailureInfo`` safety discipline from
Prompt 2 (stable code, safe message, small structured context; never raw
stack traces or unbounded workbook content).

Identifier policy: ``warning_id`` is a random identifier
(``data_compass.identifiers.new_id``), not deterministic -- unlike
``workbook_profile_id``/``worksheet_profile_id``, a warning has no
natural content-derived identity worth deduplicating against; the
replace-on-re-profile strategy (see
``data_compass.storage.workbook_profile_repository`` module docstring)
is instead implemented here via
:meth:`ProfileWarningRepository.replace_all_for_workbook`, which deletes
every prior warning for a workbook profile before inserting the fresh
set produced by a new profiling attempt.
"""

from __future__ import annotations

import json
import sqlite3

from data_compass.domain.profile import ProfileWarning
from data_compass.identifiers import parse_utc_iso

DEFAULT_LIST_LIMIT = 500
MAX_LIST_LIMIT = 5000


def _row_to_warning(row: sqlite3.Row) -> ProfileWarning:
    return ProfileWarning(
        warning_id=row["warning_id"],
        workbook_profile_id=row["workbook_profile_id"],
        worksheet_profile_id=row["worksheet_profile_id"],
        code=row["code"],
        message=row["message"],
        occurred_at=parse_utc_iso(row["occurred_at"]),
        context=json.loads(row["context_json"]) if row["context_json"] else {},
    )


class ProfileWarningRepository:
    """SQLite-backed persistence for :class:`ProfileWarning`."""

    def create(self, conn: sqlite3.Connection, warning: ProfileWarning) -> None:
        conn.execute(
            """
            INSERT INTO profile_warnings (
                warning_id, workbook_profile_id, worksheet_profile_id, code, message,
                context_json, occurred_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                warning.warning_id,
                warning.workbook_profile_id,
                warning.worksheet_profile_id,
                warning.code,
                warning.message,
                json.dumps(warning.context),
                warning.occurred_at.isoformat(),
            ),
        )

    def list_by_workbook(
        self,
        conn: sqlite3.Connection,
        workbook_profile_id: str,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[ProfileWarning]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM profile_warnings
            WHERE workbook_profile_id = ?
            ORDER BY occurred_at ASC
            LIMIT ? OFFSET ?;
            """,
            (workbook_profile_id, bounded_limit, offset),
        ).fetchall()
        return [_row_to_warning(row) for row in rows]

    def list_by_worksheet(
        self,
        conn: sqlite3.Connection,
        worksheet_profile_id: str,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> list[ProfileWarning]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM profile_warnings
            WHERE worksheet_profile_id = ?
            ORDER BY occurred_at ASC
            LIMIT ?;
            """,
            (worksheet_profile_id, bounded_limit),
        ).fetchall()
        return [_row_to_warning(row) for row in rows]

    def delete_all_for_workbook(
        self, conn: sqlite3.Connection, workbook_profile_id: str
    ) -> None:
        """Remove every warning for a workbook profile -- see module
        docstring "replace-on-re-profile strategy". Only ever called by
        the profiling service inside an already-open transaction."""
        conn.execute(
            "DELETE FROM profile_warnings WHERE workbook_profile_id = ?;",
            (workbook_profile_id,),
        )

    def replace_all_for_workbook(
        self,
        conn: sqlite3.Connection,
        workbook_profile_id: str,
        warnings: list[ProfileWarning],
    ) -> None:
        self.delete_all_for_workbook(conn, workbook_profile_id)
        for warning in warnings:
            self.create(conn, warning)


__all__ = ["ProfileWarningRepository", "DEFAULT_LIST_LIMIT", "MAX_LIST_LIMIT"]
