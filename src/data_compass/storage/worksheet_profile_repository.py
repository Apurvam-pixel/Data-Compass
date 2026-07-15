"""Storage boundary for worksheet-level structural profiles.

Only module allowed to write raw SQL against ``worksheet_profiles``. See
``data_compass.domain.profile`` for the framework-free model.

Identifier policy: ``worksheet_profile_id`` is **deterministic**, derived
from ``(workbook_profile_id, sheet_index)`` -- mirrors
``data_compass.storage.workbook_profile_repository``'s rationale for why
a profiling re-run safely replaces prior rows for the same identity
rather than accumulating duplicates. Because ``workbook_profile_id``
itself changes only if content/profiler-version changes, worksheet rows
for a stable identity are simply replaced wholesale on re-profile via
:meth:`WorksheetProfileRepository.replace_all_for_workbook` -- this
avoids needing to reconcile individual sheet insertions/deletions when a
workbook's sheet count or order could plausibly differ between two
profiling attempts (e.g. the first attempt failed partway through
enumeration).
"""

from __future__ import annotations

import sqlite3

from data_compass.domain.profile import SheetVisibility, WorksheetProfile
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import deterministic_id

#: Namespace for deterministic worksheet-profile identifiers. Must never
#: change once any real workspace has profiles persisted.
WORKSHEET_PROFILE_ID_NAMESPACE = "data-compass-worksheet-profile"

DEFAULT_LIST_LIMIT = 500
MAX_LIST_LIMIT = 5000


def compute_worksheet_profile_id(workbook_profile_id: str, sheet_index: int) -> str:
    """Pure function: the stable worksheet_profile_id for a given
    (workbook profile, sheet position) pair."""
    return deterministic_id(
        workbook_profile_id, str(sheet_index), namespace=WORKSHEET_PROFILE_ID_NAMESPACE
    )


def _row_to_worksheet_profile(row: sqlite3.Row) -> WorksheetProfile:
    return WorksheetProfile(
        worksheet_profile_id=row["worksheet_profile_id"],
        workbook_profile_id=row["workbook_profile_id"],
        sheet_index=row["sheet_index"],
        sheet_name=row["sheet_name"],
        visibility=SheetVisibility(row["visibility"]),
        is_empty=bool(row["is_empty"]),
        internal_sheet_ref=row["internal_sheet_ref"],
        reported_dimension=row["reported_dimension"],
        reported_max_row=row["reported_max_row"],
        reported_max_column=row["reported_max_column"],
        observed_max_row=row["observed_max_row"],
        observed_max_column=row["observed_max_column"],
        non_empty_cell_count=row["non_empty_cell_count"],
        populated_row_count=row["populated_row_count"],
        merged_range_count=row["merged_range_count"],
        formula_cell_count=row["formula_cell_count"],
        hyperlink_count=row["hyperlink_count"],
        comment_count=row["comment_count"],
        hidden_row_count=row["hidden_row_count"],
        hidden_column_count=row["hidden_column_count"],
        warning_count=row["warning_count"],
        is_complete=bool(row["is_complete"]),
    )


class WorksheetProfileRepository:
    """SQLite-backed persistence for :class:`WorksheetProfile`."""

    def get(self, conn: sqlite3.Connection, worksheet_profile_id: str) -> WorksheetProfile | None:
        row = conn.execute(
            "SELECT * FROM worksheet_profiles WHERE worksheet_profile_id = ?;",
            (worksheet_profile_id,),
        ).fetchone()
        return _row_to_worksheet_profile(row) if row is not None else None

    def require(self, conn: sqlite3.Connection, worksheet_profile_id: str) -> WorksheetProfile:
        profile = self.get(conn, worksheet_profile_id)
        if profile is None:
            raise NotFoundError(
                f"No worksheet profile found with worksheet_profile_id={worksheet_profile_id!r}.",
                details={"worksheet_profile_id": worksheet_profile_id},
            )
        return profile

    def list_by_workbook(
        self,
        conn: sqlite3.Connection,
        workbook_profile_id: str,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[WorksheetProfile]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM worksheet_profiles
            WHERE workbook_profile_id = ?
            ORDER BY sheet_index ASC
            LIMIT ? OFFSET ?;
            """,
            (workbook_profile_id, bounded_limit, offset),
        ).fetchall()
        return [_row_to_worksheet_profile(row) for row in rows]

    def delete_all_for_workbook(self, conn: sqlite3.Connection, workbook_profile_id: str) -> None:
        """Remove every worksheet-profile row for a workbook profile --
        the first half of the replace-on-re-profile strategy (see module
        docstring). Never called standalone by the CLI; only the
        profiling service orchestrates delete-then-reinsert, inside a
        single transaction, so a crash never leaves a workbook profile
        with a stale or partial set of worksheet rows."""
        conn.execute(
            "DELETE FROM worksheet_profiles WHERE workbook_profile_id = ?;",
            (workbook_profile_id,),
        )

    def create(self, conn: sqlite3.Connection, profile: WorksheetProfile) -> None:
        conn.execute(
            """
            INSERT INTO worksheet_profiles (
                worksheet_profile_id, workbook_profile_id, sheet_index, sheet_name,
                visibility, internal_sheet_ref, reported_dimension, reported_max_row,
                reported_max_column, observed_max_row, observed_max_column, is_empty,
                non_empty_cell_count, populated_row_count, merged_range_count,
                formula_cell_count, hyperlink_count, comment_count, hidden_row_count,
                hidden_column_count, warning_count, is_complete
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                profile.worksheet_profile_id,
                profile.workbook_profile_id,
                profile.sheet_index,
                profile.sheet_name,
                profile.visibility.value,
                profile.internal_sheet_ref,
                profile.reported_dimension,
                profile.reported_max_row,
                profile.reported_max_column,
                profile.observed_max_row,
                profile.observed_max_column,
                1 if profile.is_empty else 0,
                profile.non_empty_cell_count,
                profile.populated_row_count,
                profile.merged_range_count,
                profile.formula_cell_count,
                profile.hyperlink_count,
                profile.comment_count,
                profile.hidden_row_count,
                profile.hidden_column_count,
                profile.warning_count,
                1 if profile.is_complete else 0,
            ),
        )

    def replace_all_for_workbook(
        self, conn: sqlite3.Connection, workbook_profile_id: str, profiles: list[WorksheetProfile]
    ) -> None:
        """Atomically replace every worksheet-profile row for a workbook
        profile with ``profiles`` (delete-then-reinsert within whatever
        transaction the caller has already opened -- see
        ``data_compass.storage.transaction``)."""
        self.delete_all_for_workbook(conn, workbook_profile_id)
        for profile in profiles:
            self.create(conn, profile)


__all__ = [
    "WorksheetProfileRepository",
    "compute_worksheet_profile_id",
    "WORKSHEET_PROFILE_ID_NAMESPACE",
    "DEFAULT_LIST_LIMIT",
    "MAX_LIST_LIMIT",
]
