"""Application service: portable structural-profile JSON export.

Produces a JSON snapshot of the structural-profiling registry
(workbook profiles, worksheet profiles, profile warnings) that can be
inspected, diffed, or handed to another machine -- mirrors
``data_compass.services.manifest_service`` (Prompt 3)'s export shape and
pagination discipline.

Portability (see docs/WORKBOOK_PROFILING.md "Portable profile export"):
every field already exported here is machine-independent by
construction -- IDs, digests-derived content_id, detected format,
counts/bounds, and ``internal_sheet_ref`` (a path *inside* the ZIP
container, e.g. ``"xl/worksheets/sheet1.xml"`` -- portable identity of a
part within the archived bytes, never a filesystem path on this
machine). Nothing in this export is ever excluded for portability
reasons the way ``SourceRoot.root_path`` is in the Prompt 3 manifest,
because a structural profile never stores a machine-specific path in
the first place.

Cell-content exclusion (see ``data_compass.domain.profile`` module
docstring "Core principle"): this export can never leak full cell
business content, because the underlying domain model never captures
it -- only counts, bounds, and flags. There is no redaction step here
because there is nothing to redact.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from data_compass.identifiers import utcnow_iso
from data_compass.storage.database import get_connection
from data_compass.storage.profile_warning_repository import ProfileWarningRepository
from data_compass.storage.worksheet_profile_repository import WorksheetProfileRepository
from data_compass.storage.workbook_profile_repository import WorkbookProfileRepository

#: Export schema version, independent of the database schema_migrations
#: version and independent of ``docs/WORKBOOK_PROFILING.md``'s profiler
#: identity -- bump this only if the *export's own* JSON shape changes
#: in a way older export readers could not tolerate.
PROFILE_EXPORT_VERSION = 1

#: Page size used internally while paging through each table for export.
_EXPORT_PAGE_SIZE = 500


def _paginate(list_fn) -> list[Any]:
    """Call ``list_fn(limit=..., offset=...)`` repeatedly until an empty
    page is returned, accumulating every row -- bounded per-call,
    unbounded only in aggregate (see
    ``data_compass.services.manifest_service`` for the identical
    pattern this mirrors)."""
    results: list[Any] = []
    offset = 0
    while True:
        page = list_fn(limit=_EXPORT_PAGE_SIZE, offset=offset)
        if not page:
            break
        results.extend(page)
        offset += len(page)
    return results


class ProfileExportService:
    """Application service for exporting a portable structural-profile
    snapshot."""

    def __init__(self, database_file: Path) -> None:
        self._database_file = database_file
        self._workbook_profiles = WorkbookProfileRepository()
        self._worksheet_profiles = WorksheetProfileRepository()
        self._warnings = ProfileWarningRepository()

    def build_export(self, *, status: str | None = None) -> dict[str, Any]:
        """Build the export as a plain JSON-serializable dict.

        ``status`` optionally restricts the exported workbook profiles to
        a single :class:`~data_compass.domain.profile.ProfileStatus`
        value (e.g. only export ``"failed"`` profiles for triage).
        Worksheet profiles and warnings are always scoped to whichever
        workbook profiles ended up in the export.
        """
        from data_compass.domain.profile import ProfileStatus

        status_filter = ProfileStatus(status) if status is not None else None

        conn = get_connection(self._database_file)
        try:
            workbook_profiles = _paginate(
                lambda *, limit, offset: self._workbook_profiles.list(
                    conn, status=status_filter, limit=limit, offset=offset
                )
            )

            worksheet_profiles: list[Any] = []
            warnings: list[Any] = []
            for profile in workbook_profiles:
                worksheet_profiles.extend(
                    _paginate(
                        lambda *, limit, offset, _wid=profile.workbook_profile_id: (
                            self._worksheet_profiles.list_by_workbook(
                                conn, _wid, limit=limit, offset=offset
                            )
                        )
                    )
                )
                warnings.extend(
                    _paginate(
                        lambda *, limit, offset, _wid=profile.workbook_profile_id: (
                            self._warnings.list_by_workbook(
                                conn, _wid, limit=limit, offset=offset
                            )
                        )
                    )
                )
        finally:
            conn.close()

        def workbook_profile_to_dict(profile) -> dict[str, Any]:
            return {
                "workbook_profile_id": profile.workbook_profile_id,
                "content_id": profile.content_id,
                "profiler_name": profile.profiler_name,
                "profiler_version": profile.profiler_version,
                "declared_extension": profile.declared_extension,
                "detected_format": profile.detected_format.value,
                "extension_format_agree": profile.extension_format_agree,
                "status": profile.status.value,
                "reader_backend": profile.reader_backend,
                "sheet_count": profile.sheet_count,
                "visible_sheet_count": profile.visible_sheet_count,
                "hidden_sheet_count": profile.hidden_sheet_count,
                "very_hidden_sheet_count": profile.very_hidden_sheet_count,
                "defined_name_count": profile.defined_name_count,
                "external_link_count": profile.external_link_count,
                "has_macros": profile.has_macros,
                "workbook_protected": profile.workbook_protected,
                "calc_mode": profile.calc_mode,
                "date_system": profile.date_system,
                "warning_count": profile.warning_count,
                "error_count": profile.error_count,
                "profiling_run_id": profile.profiling_run_id,
                "profiled_at": profile.profiled_at.isoformat(),
                "metadata": profile.metadata,
            }

        def worksheet_profile_to_dict(sheet) -> dict[str, Any]:
            return {
                "worksheet_profile_id": sheet.worksheet_profile_id,
                "workbook_profile_id": sheet.workbook_profile_id,
                "sheet_index": sheet.sheet_index,
                "sheet_name": sheet.sheet_name,
                "visibility": sheet.visibility.value,
                "internal_sheet_ref": sheet.internal_sheet_ref,
                "reported_dimension": sheet.reported_dimension,
                "reported_max_row": sheet.reported_max_row,
                "reported_max_column": sheet.reported_max_column,
                "observed_max_row": sheet.observed_max_row,
                "observed_max_column": sheet.observed_max_column,
                "is_empty": sheet.is_empty,
                "non_empty_cell_count": sheet.non_empty_cell_count,
                "populated_row_count": sheet.populated_row_count,
                "merged_range_count": sheet.merged_range_count,
                "formula_cell_count": sheet.formula_cell_count,
                "hyperlink_count": sheet.hyperlink_count,
                "comment_count": sheet.comment_count,
                "hidden_row_count": sheet.hidden_row_count,
                "hidden_column_count": sheet.hidden_column_count,
                "warning_count": sheet.warning_count,
                "is_complete": sheet.is_complete,
            }

        def warning_to_dict(warning) -> dict[str, Any]:
            return {
                "warning_id": warning.warning_id,
                "workbook_profile_id": warning.workbook_profile_id,
                "worksheet_profile_id": warning.worksheet_profile_id,
                "code": warning.code,
                "message": warning.message,
                "context": warning.context,
                "occurred_at": warning.occurred_at.isoformat(),
            }

        return {
            "profile_export_version": PROFILE_EXPORT_VERSION,
            "generated_at": utcnow_iso(),
            "workbook_profiles": [workbook_profile_to_dict(p) for p in workbook_profiles],
            "worksheet_profiles": [worksheet_profile_to_dict(s) for s in worksheet_profiles],
            "profile_warnings": [warning_to_dict(w) for w in warnings],
        }

    def export_to_file(self, destination: Path, *, status: str | None = None) -> Path:
        """Build the export and write it as pretty-printed JSON to
        ``destination``. Returns ``destination`` for convenience."""
        export = self.build_export(status=status)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8") as fh:
            json.dump(export, fh, indent=2, sort_keys=False)
            fh.write("\n")
        return destination


__all__ = ["ProfileExportService", "PROFILE_EXPORT_VERSION"]
