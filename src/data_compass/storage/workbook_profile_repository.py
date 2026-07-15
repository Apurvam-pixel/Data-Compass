"""Storage boundary for workbook-level structural profiles.

Only module allowed to write raw SQL against ``workbook_profiles``. See
``data_compass.domain.profile`` for the framework-free model and
docs/WORKBOOK_PROFILING.md "Profile identity and idempotency" for the
full design rationale.

Identifier policy (see docs/DECISIONS.md D9/D12 and
``data_compass.identifiers``): ``workbook_profile_id`` is **deterministic**,
derived from ``(content_id, profiler_name, profiler_version)`` -- the same
content re-profiled with the same profiler name+version always resolves
to the same row. This is a deliberate extension of the same pattern used
for ``content_id`` in Prompt 3 (docs/DECISIONS.md D12): profiling a piece
of immutable, content-addressed bytes with a fixed profiler version is a
pure function, so ``upsert`` intentionally *replaces* the row's fields
rather than refusing a second write -- this is not "overwriting historical
truth" (docs/DATA_INVARIANTS.md #1 is about source data, never about a
profiler's own re-derivable structural facts); it lets a previously
FAILED/incomplete profiling attempt be safely retried and corrected in
place. Callers that need before/after history of profiling attempts rely
on the processing-run/audit-event trail (Prompt 2), not row history here.
"""

from __future__ import annotations

import json
import sqlite3

from data_compass.domain.profile import DetectedFormat, ProfileStatus, WorkbookProfile
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import deterministic_id, parse_utc_iso

#: Namespace for deterministic workbook-profile identifiers. Must never
#: change once any real workspace has profiles persisted -- changing it
#: would silently mint new IDs for already-profiled content (mirrors
#: docs/SOURCE_CUSTODY.md's warning for ``CONTENT_ID_NAMESPACE``).
WORKBOOK_PROFILE_ID_NAMESPACE = "data-compass-workbook-profile"

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 1000


def compute_workbook_profile_id(
    content_id: str, profiler_name: str, profiler_version: str
) -> str:
    """Pure function: the stable workbook_profile_id for a given
    (content, profiler identity) tuple."""
    return deterministic_id(
        content_id, profiler_name, profiler_version, namespace=WORKBOOK_PROFILE_ID_NAMESPACE
    )


def _row_to_workbook_profile(row: sqlite3.Row) -> WorkbookProfile:
    return WorkbookProfile(
        workbook_profile_id=row["workbook_profile_id"],
        content_id=row["content_id"],
        profiler_name=row["profiler_name"],
        profiler_version=row["profiler_version"],
        declared_extension=row["declared_extension"],
        detected_format=DetectedFormat(row["detected_format"]),
        extension_format_agree=bool(row["extension_format_agree"]),
        status=ProfileStatus(row["status"]),
        profiling_run_id=row["profiling_run_id"],
        profiled_at=parse_utc_iso(row["profiled_at"]),
        reader_backend=row["reader_backend"],
        sheet_count=row["sheet_count"],
        visible_sheet_count=row["visible_sheet_count"],
        hidden_sheet_count=row["hidden_sheet_count"],
        very_hidden_sheet_count=row["very_hidden_sheet_count"],
        defined_name_count=row["defined_name_count"],
        external_link_count=row["external_link_count"],
        has_macros=(bool(row["has_macros"]) if row["has_macros"] is not None else None),
        workbook_protected=(
            bool(row["workbook_protected"]) if row["workbook_protected"] is not None else None
        ),
        calc_mode=row["calc_mode"],
        date_system=row["date_system"],
        warning_count=row["warning_count"],
        error_count=row["error_count"],
        metadata=json.loads(row["metadata_json"]) if row["metadata_json"] else {},
    )


class WorkbookProfileRepository:
    """SQLite-backed persistence for :class:`WorkbookProfile`."""

    def get(self, conn: sqlite3.Connection, workbook_profile_id: str) -> WorkbookProfile | None:
        row = conn.execute(
            "SELECT * FROM workbook_profiles WHERE workbook_profile_id = ?;",
            (workbook_profile_id,),
        ).fetchone()
        return _row_to_workbook_profile(row) if row is not None else None

    def require(self, conn: sqlite3.Connection, workbook_profile_id: str) -> WorkbookProfile:
        profile = self.get(conn, workbook_profile_id)
        if profile is None:
            raise NotFoundError(
                f"No workbook profile found with workbook_profile_id={workbook_profile_id!r}.",
                details={"workbook_profile_id": workbook_profile_id},
            )
        return profile

    def get_by_identity(
        self,
        conn: sqlite3.Connection,
        *,
        content_id: str,
        profiler_name: str,
        profiler_version: str,
    ) -> WorkbookProfile | None:
        """Look up an existing profile by its natural identity, without
        needing to precompute ``workbook_profile_id`` yourself."""
        return self.get(
            conn, compute_workbook_profile_id(content_id, profiler_name, profiler_version)
        )

    def upsert(self, conn: sqlite3.Connection, profile: WorkbookProfile) -> None:
        """Insert a new profile, or replace an existing one with the same
        identity (see module docstring for why replace is the correct,
        safe behavior here, not a violation of docs/DATA_INVARIANTS.md #1).
        """
        conn.execute(
            """
            INSERT INTO workbook_profiles (
                workbook_profile_id, content_id, profiler_name, profiler_version,
                declared_extension, detected_format, extension_format_agree,
                reader_backend, status, sheet_count, visible_sheet_count,
                hidden_sheet_count, very_hidden_sheet_count, defined_name_count,
                external_link_count, has_macros, workbook_protected, calc_mode,
                date_system, warning_count, error_count, profiling_run_id,
                profiled_at, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (workbook_profile_id) DO UPDATE SET
                declared_extension = excluded.declared_extension,
                detected_format = excluded.detected_format,
                extension_format_agree = excluded.extension_format_agree,
                reader_backend = excluded.reader_backend,
                status = excluded.status,
                sheet_count = excluded.sheet_count,
                visible_sheet_count = excluded.visible_sheet_count,
                hidden_sheet_count = excluded.hidden_sheet_count,
                very_hidden_sheet_count = excluded.very_hidden_sheet_count,
                defined_name_count = excluded.defined_name_count,
                external_link_count = excluded.external_link_count,
                has_macros = excluded.has_macros,
                workbook_protected = excluded.workbook_protected,
                calc_mode = excluded.calc_mode,
                date_system = excluded.date_system,
                warning_count = excluded.warning_count,
                error_count = excluded.error_count,
                profiling_run_id = excluded.profiling_run_id,
                profiled_at = excluded.profiled_at,
                metadata_json = excluded.metadata_json;
            """,
            (
                profile.workbook_profile_id,
                profile.content_id,
                profile.profiler_name,
                profile.profiler_version,
                profile.declared_extension,
                profile.detected_format.value,
                1 if profile.extension_format_agree else 0,
                profile.reader_backend,
                profile.status.value,
                profile.sheet_count,
                profile.visible_sheet_count,
                profile.hidden_sheet_count,
                profile.very_hidden_sheet_count,
                profile.defined_name_count,
                profile.external_link_count,
                (None if profile.has_macros is None else (1 if profile.has_macros else 0)),
                (
                    None
                    if profile.workbook_protected is None
                    else (1 if profile.workbook_protected else 0)
                ),
                profile.calc_mode,
                profile.date_system,
                profile.warning_count,
                profile.error_count,
                profile.profiling_run_id,
                profile.profiled_at.isoformat(),
                json.dumps(profile.metadata),
            ),
        )

    def list(
        self,
        conn: sqlite3.Connection,
        *,
        status: ProfileStatus | None = None,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[WorkbookProfile]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        if status is not None:
            rows = conn.execute(
                """
                SELECT * FROM workbook_profiles
                WHERE status = ?
                ORDER BY profiled_at DESC
                LIMIT ? OFFSET ?;
                """,
                (status.value, bounded_limit, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM workbook_profiles
                ORDER BY profiled_at DESC
                LIMIT ? OFFSET ?;
                """,
                (bounded_limit, offset),
            ).fetchall()
        return [_row_to_workbook_profile(row) for row in rows]

    def list_by_run(
        self,
        conn: sqlite3.Connection,
        profiling_run_id: str,
        *,
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> list[WorkbookProfile]:
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM workbook_profiles
            WHERE profiling_run_id = ?
            ORDER BY profiled_at ASC
            LIMIT ?;
            """,
            (profiling_run_id, bounded_limit),
        ).fetchall()
        return [_row_to_workbook_profile(row) for row in rows]

    def list_unprofiled_content_ids(
        self,
        conn: sqlite3.Connection,
        *,
        profiler_name: str,
        profiler_version: str,
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> list[str]:
        """Return ``content_id`` values that are archived
        (``archive_objects``) but have no ``workbook_profiles`` row yet
        for this exact ``(profiler_name, profiler_version)`` identity.

        This is a deliberate, narrow cross-table read (joining against
        ``archive_objects``, owned by
        ``data_compass.storage.archive_repository``) rather than pulling
        every archived content_id into Python and filtering there -- see
        docs/ARCHITECTURE.md "Performance and scale discipline". It
        mirrors the precedent of
        ``SourceObservationRepository.find_duplicate_content_ids``: a
        bounded, indexed aggregate/join query kept inside a repository
        method rather than reimplemented ad hoc by every caller. Never
        used by the CLI directly -- only by
        ``data_compass.services.workbook_profiling_service``.
        """
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT ao.content_id AS content_id
            FROM archive_objects ao
            LEFT JOIN workbook_profiles wp
                ON wp.content_id = ao.content_id
                AND wp.profiler_name = ?
                AND wp.profiler_version = ?
            WHERE wp.workbook_profile_id IS NULL
            ORDER BY ao.archived_at ASC
            LIMIT ?;
            """,
            (profiler_name, profiler_version, bounded_limit),
        ).fetchall()
        return [row["content_id"] for row in rows]


__all__ = [
    "WorkbookProfileRepository",
    "compute_workbook_profile_id",
    "WORKBOOK_PROFILE_ID_NAMESPACE",
    "DEFAULT_LIST_LIMIT",
    "MAX_LIST_LIMIT",
]
