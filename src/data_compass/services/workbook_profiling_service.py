"""Application service: workbook structural profiling orchestration.

Ties together format identification
(``data_compass.infra.format_detection``), the OOXML structural reader
(``data_compass.infra.ooxml_reader``), the profile storage boundary
(``data_compass.storage.workbook_profile_repository`` /
``worksheet_profile_repository`` / ``profile_warning_repository``),
processing runs (``data_compass.services.run_service``), and audit
events into one coherent operation: structurally profiling a single
archived piece of content, or a bounded batch of not-yet-profiled
content.

Profiling always reads from the immutable, content-addressed archive
(``archive_objects`` / ``source_archive/``, Prompt 3) -- never from a
source root's original location -- so profiling can never touch, let
alone modify, a user's original file (docs/DATA_INVARIANTS.md #12).

Profiler identity (see docs/WORKBOOK_PROFILING.md "Profile identity and
idempotency"): ``PROFILER_NAME``/``PROFILER_VERSION`` identify *this*
profiling subsystem's logic as a whole (which structural facts it
computes, which warning codes it emits) -- a broader concept than
``reader_backend`` (which identifies the specific parsing engine used
for one format, e.g. ``"stdlib_ooxml_v1"``). Bumping ``PROFILER_VERSION``
is how a future change to the profiling logic itself (new fields, fixed
bugs in counting) would deliberately invalidate old profiles and cause
them to be recomputed, while ``reader_backend`` can vary format-by-format
independent of the profiler's own version.

Status policy (see docs/WORKBOOK_PROFILING.md "Profile status model"):
every attempt ends in exactly one ``ProfileStatus`` -- ``UNSUPPORTED`` for
legacy ``.xls`` (no safe reader), ``BLOCKED_ENCRYPTED`` for a
password-protected/encrypted package, ``DEFERRED`` for delimited text
(CSV structural profiling is out of scope for Prompt 4), ``FAILED`` for
an invalid/malformed/unrecognized container or an unexpected read error,
and ``COMPLETED``/``COMPLETED_WITH_WARNINGS`` for a successful OOXML
structural scan depending on whether any diagnostic warnings were
recorded.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from data_compass.config.paths import WorkspaceLayout
from data_compass.domain.audit import new_audit_event
from data_compass.domain.profile import (
    DetectedFormat,
    ProfileStatus,
    ProfileWarning,
    WorkbookProfile,
    WorksheetProfile,
)
from data_compass.domain.runs import FailureCategory
from data_compass.exceptions import ValidationError
from data_compass.identifiers import new_id, utcnow
from data_compass.infra.format_detection import FormatDetectionResult, identify_format
from data_compass.infra.ooxml_reader import (
    OoxmlStructuralReadError,
    WorkbookStructure,
    WorksheetStructure,
    read_ooxml_structure,
)
from data_compass.infra.zip_safety import DEFAULT_ZIP_SAFETY_LIMITS, ZipSafetyLimits
from data_compass.logging import get_logger
from data_compass.services.run_service import RunService
from data_compass.storage.archive_repository import ArchiveObjectRepository
from data_compass.storage.audit_repository import AuditEventRepository
from data_compass.storage.content_repository import ContentObjectRepository
from data_compass.storage.database import get_connection, transaction
from data_compass.storage.profile_warning_repository import ProfileWarningRepository
from data_compass.storage.source_observation_repository import SourceObservationRepository
from data_compass.storage.worksheet_profile_repository import (
    WorksheetProfileRepository,
    compute_worksheet_profile_id,
)
from data_compass.storage.workbook_profile_repository import (
    WorkbookProfileRepository,
    compute_workbook_profile_id,
)

logger = get_logger(__name__)

#: Identity of the profiling logic itself -- see module docstring
#: "Profiler identity". Bump PROFILER_VERSION (never PROFILER_NAME for an
#: ordinary version bump) when the set of structural facts or warning
#: codes this service computes changes; this deterministically mints new
#: workbook_profile_id values so old and new profiles coexist rather
#: than colliding.
PROFILER_NAME = "data_compass_structural_profiler"
PROFILER_VERSION = "1.0.0"


@dataclass(frozen=True)
class BatchProfilingResult:
    """Outcome of profiling a bounded batch of not-yet-profiled content."""

    run_id: str
    counters: dict[str, int] = field(default_factory=dict)
    workbook_profile_ids: tuple[str, ...] = field(default_factory=tuple)


def _split_code_and_message(raw: str) -> tuple[str, str]:
    """A warning string like 'extension_format_mismatch: extension=...'
    becomes ('extension_format_mismatch', 'extension=...'). A string with
    no ': ' separator becomes ('general', raw)."""
    if ": " in raw:
        code, _, message = raw.partition(": ")
        return code, message
    return "general", raw


class WorkbookProfilingService:
    """Application service for structural workbook profiling."""

    def __init__(
        self,
        database_file: Path,
        workspace: WorkspaceLayout,
        *,
        limits: ZipSafetyLimits = DEFAULT_ZIP_SAFETY_LIMITS,
    ) -> None:
        self._database_file = database_file
        self._workspace = workspace
        self._limits = limits
        self._runs = RunService(database_file)
        self._content = ContentObjectRepository()
        self._archives = ArchiveObjectRepository()
        self._observations = SourceObservationRepository()
        self._workbook_profiles = WorkbookProfileRepository()
        self._worksheet_profiles = WorksheetProfileRepository()
        self._warnings = ProfileWarningRepository()
        self._events = AuditEventRepository()

    # -- public operations ----------------------------------------------------

    def profile_content(self, content_id: str) -> WorkbookProfile:
        """Structurally profile a single archived content object.

        Idempotent: re-profiling the same content with the current
        PROFILER_NAME/PROFILER_VERSION replaces the prior profile for
        that identity (see
        data_compass.storage.workbook_profile_repository module
        docstring) rather than creating a duplicate row.
        """
        run = self._runs.create_run(
            "workbook_profiling",
            context={
                "content_id": content_id,
                "profiler_name": PROFILER_NAME,
                "profiler_version": PROFILER_VERSION,
            },
        )
        self._runs.start_run(run.run_id)

        try:
            profile = self._profile_one(content_id, run_id=run.run_id)
        except ValidationError as exc:
            self._runs.fail_run(
                run.run_id,
                category=FailureCategory.VALIDATION,
                code="workbook_profiling_precondition_failed",
                message=str(exc),
                context=exc.details,
            )
            raise

        with_warnings = profile.status == ProfileStatus.COMPLETED_WITH_WARNINGS
        self._runs.complete_run(
            run.run_id,
            summary={"content_id": content_id, "status": profile.status.value},
            with_warnings=with_warnings,
        )

        conn = get_connection(self._database_file)
        try:
            with transaction(conn):
                self._events.append(
                    conn,
                    new_audit_event(
                        "workbook_profiled",
                        run_id=run.run_id,
                        payload={
                            "content_id": content_id,
                            "workbook_profile_id": profile.workbook_profile_id,
                            "status": profile.status.value,
                        },
                    ),
                )
        finally:
            conn.close()

        return profile

    def profile_pending(self, *, limit: int = 50) -> BatchProfilingResult:
        """Profile up to `limit` archived content objects that have no
        profile yet under the current profiler identity (bounded batch,
        see docs/WORKBOOK_PROFILING.md "Bounded batch profiling"). One
        run wraps the whole batch; each content object's own outcome is
        counted, and one bad workbook never aborts the rest of the batch
        (docs/DATA_INVARIANTS.md #2 -- every candidate must reach an
        explainable state)."""
        precheck_conn = get_connection(self._database_file)
        try:
            content_ids = self._workbook_profiles.list_unprofiled_content_ids(
                precheck_conn,
                profiler_name=PROFILER_NAME,
                profiler_version=PROFILER_VERSION,
                limit=limit,
            )
        finally:
            precheck_conn.close()

        run = self._runs.create_run(
            "workbook_profiling_batch",
            context={
                "profiler_name": PROFILER_NAME,
                "profiler_version": PROFILER_VERSION,
                "candidate_count": len(content_ids),
            },
        )
        self._runs.start_run(run.run_id)

        counters: dict[str, int] = {status.value: 0 for status in ProfileStatus}
        counters["total"] = 0
        counters["errors"] = 0
        profile_ids: list[str] = []

        for content_id in content_ids:
            counters["total"] += 1
            try:
                profile = self._profile_one(content_id, run_id=run.run_id)
                counters[profile.status.value] += 1
                profile_ids.append(profile.workbook_profile_id)
            except ValidationError as exc:
                # A precondition failure for one content object (e.g. no
                # archive record) is recorded and counted, never allowed
                # to abort the rest of the batch.
                counters["errors"] += 1
                logger.warning(
                    "Skipping content_id=%s during batch profiling: %s", content_id, exc
                )

        with_warnings = (
            counters["errors"] > 0
            or counters[ProfileStatus.FAILED.value] > 0
            or counters[ProfileStatus.COMPLETED_WITH_WARNINGS.value] > 0
        )
        self._runs.complete_run(run.run_id, summary=counters, with_warnings=with_warnings)

        conn = get_connection(self._database_file)
        try:
            with transaction(conn):
                self._events.append(
                    conn,
                    new_audit_event(
                        "workbook_profiling_batch_summary",
                        run_id=run.run_id,
                        payload=counters,
                    ),
                )
        finally:
            conn.close()

        return BatchProfilingResult(
            run_id=run.run_id, counters=counters, workbook_profile_ids=tuple(profile_ids)
        )

    # -- internal orchestration -------------------------------------------------

    def _resolve_declared_extension(self, conn, content_id: str) -> str:
        """Best-effort: the extension this content was first observed
        under (see SourceObservationRepository.list_by_content_id,
        ordered oldest-first). Extension is only ever a hint for format
        identification (never validated/trusted structurally) -- see
        data_compass.infra.format_detection module docstring. Returns ""
        if no source observation exists for this content, which
        identify_format handles gracefully (it will simply report
        extension_format_agree=False for anything but pure signature
        matches)."""
        observations = self._observations.list_by_content_id(conn, content_id, limit=1)
        return observations[0].extension if observations else ""

    def _profile_one(self, content_id: str, *, run_id: str) -> WorkbookProfile:
        conn = get_connection(self._database_file)
        try:
            self._content.require(conn, content_id)
            archive = self._archives.get_by_content_id(conn, content_id)
            if archive is None:
                raise ValidationError(
                    f"Content {content_id!r} has no archived copy; profiling only ever reads "
                    "from the immutable archive, never a source root's original location.",
                    details={"content_id": content_id},
                )
            declared_extension = self._resolve_declared_extension(conn, content_id)
        finally:
            conn.close()

        archive_path = self._workspace.source_archive / archive.archive_relative_path

        workbook_profile_id = compute_workbook_profile_id(
            content_id, PROFILER_NAME, PROFILER_VERSION
        )
        profiled_at = utcnow()

        detection = identify_format(
            archive_path, declared_extension=declared_extension, limits=self._limits
        )

        profile, worksheets, warnings = self._build_profile(
            workbook_profile_id=workbook_profile_id,
            content_id=content_id,
            declared_extension=detection.declared_extension,
            detection=detection,
            archive_path=archive_path,
            run_id=run_id,
            profiled_at=profiled_at,
        )

        conn = get_connection(self._database_file)
        try:
            with transaction(conn):
                self._workbook_profiles.upsert(conn, profile)
                self._worksheet_profiles.replace_all_for_workbook(
                    conn, workbook_profile_id, worksheets
                )
                self._warnings.replace_all_for_workbook(conn, workbook_profile_id, warnings)
        finally:
            conn.close()

        return profile

    def _build_profile(
        self,
        *,
        workbook_profile_id: str,
        content_id: str,
        declared_extension: str,
        detection: FormatDetectionResult,
        archive_path: Path,
        run_id: str,
        profiled_at,
    ) -> tuple[WorkbookProfile, list[WorksheetProfile], list[ProfileWarning]]:
        warnings: list[ProfileWarning] = []
        worksheets: list[WorksheetProfile] = []

        def add_warning(raw: str, *, worksheet_profile_id: str | None = None) -> None:
            code, message = _split_code_and_message(raw)
            warnings.append(
                ProfileWarning(
                    warning_id=new_id(),
                    workbook_profile_id=workbook_profile_id,
                    worksheet_profile_id=worksheet_profile_id,
                    code=code,
                    message=message,
                    occurred_at=profiled_at,
                )
            )

        for raw in detection.warnings:
            add_warning(raw)

        base_kwargs = dict(
            workbook_profile_id=workbook_profile_id,
            content_id=content_id,
            profiler_name=PROFILER_NAME,
            profiler_version=PROFILER_VERSION,
            declared_extension=declared_extension,
            detected_format=detection.detected_format,
            extension_format_agree=detection.extension_format_agree,
            profiling_run_id=run_id,
            profiled_at=profiled_at,
            reader_backend=detection.reader_backend,
        )

        if not detection.supported_for_profiling:
            status = self._status_for_unsupported(detection.detected_format)
            is_failure = status == ProfileStatus.FAILED
            if is_failure:
                # UNSUPPORTED/BLOCKED_ENCRYPTED/DEFERRED are self-explanatory
                # via their status value alone (see ProfileStatus docstrings)
                # -- but FAILED (invalid/malformed/unrecognized container)
                # must always carry at least one diagnostic warning, per
                # ProfileStatus.FAILED's own docstring ("see error_count and
                # the associated ProfileWarning rows for safe diagnostic
                # detail"). Never leave a FAILED profile with zero
                # explanation of why.
                add_warning(
                    f"unsupported_or_invalid_container: detected_format="
                    f"{detection.detected_format.value!r}"
                )
            profile = WorkbookProfile(
                **base_kwargs,
                status=status,
                warning_count=len(warnings),
                error_count=1 if is_failure else 0,
            )
            return profile, worksheets, warnings

        try:
            structure: WorkbookStructure = read_ooxml_structure(archive_path, limits=self._limits)
        except OoxmlStructuralReadError as exc:
            add_warning(f"workbook_read_failed: {exc.message}")
            profile = WorkbookProfile(
                **base_kwargs,
                status=ProfileStatus.FAILED,
                warning_count=len(warnings),
                error_count=1,
            )
            return profile, worksheets, warnings

        for raw in structure.warnings:
            add_warning(raw)

        for sheet in structure.worksheets:
            worksheet_profile_id = compute_worksheet_profile_id(
                workbook_profile_id, sheet.sheet_index
            )
            for raw in sheet.warnings:
                add_warning(raw, worksheet_profile_id=worksheet_profile_id)
            worksheets.append(
                self._to_worksheet_profile(workbook_profile_id, worksheet_profile_id, sheet)
            )

        any_incomplete = any(not w.is_complete for w in worksheets)
        status = (
            ProfileStatus.COMPLETED_WITH_WARNINGS
            if (warnings or any_incomplete)
            else ProfileStatus.COMPLETED
        )

        profile = WorkbookProfile(
            **base_kwargs,
            status=status,
            sheet_count=structure.sheet_count,
            visible_sheet_count=structure.visible_sheet_count,
            hidden_sheet_count=structure.hidden_sheet_count,
            very_hidden_sheet_count=structure.very_hidden_sheet_count,
            defined_name_count=structure.defined_name_count,
            external_link_count=structure.external_link_count,
            has_macros=structure.has_macros,
            workbook_protected=structure.workbook_protected,
            calc_mode=structure.calc_mode,
            date_system=structure.date_system,
            warning_count=len(warnings),
            error_count=0,
        )
        return profile, worksheets, warnings

    @staticmethod
    def _status_for_unsupported(detected_format: DetectedFormat) -> ProfileStatus:
        if detected_format == DetectedFormat.POSSIBLY_ENCRYPTED:
            return ProfileStatus.BLOCKED_ENCRYPTED
        if detected_format == DetectedFormat.DELIMITED_TEXT:
            return ProfileStatus.DEFERRED
        if detected_format == DetectedFormat.LEGACY_XLS:
            return ProfileStatus.UNSUPPORTED
        # INVALID_ZIP / ZIP_NOT_OOXML / UNKNOWN: malformed or unrecognized
        # container -- truthfully a failure to profile, not a supported-
        # but-deferred/blocked case.
        return ProfileStatus.FAILED

    @staticmethod
    def _to_worksheet_profile(
        workbook_profile_id: str, worksheet_profile_id: str, sheet: WorksheetStructure
    ) -> WorksheetProfile:
        return WorksheetProfile(
            worksheet_profile_id=worksheet_profile_id,
            workbook_profile_id=workbook_profile_id,
            sheet_index=sheet.sheet_index,
            sheet_name=sheet.sheet_name,
            visibility=sheet.visibility,
            is_empty=sheet.is_empty,
            internal_sheet_ref=sheet.internal_sheet_ref,
            reported_dimension=sheet.reported_dimension,
            reported_max_row=sheet.reported_max_row,
            reported_max_column=sheet.reported_max_column,
            observed_max_row=sheet.observed_max_row,
            observed_max_column=sheet.observed_max_column,
            non_empty_cell_count=sheet.non_empty_cell_count,
            populated_row_count=sheet.populated_row_count,
            merged_range_count=sheet.merged_range_count,
            formula_cell_count=sheet.formula_cell_count,
            hyperlink_count=sheet.hyperlink_count,
            comment_count=sheet.comment_count,
            hidden_row_count=sheet.hidden_row_count,
            hidden_column_count=sheet.hidden_column_count,
            warning_count=len(sheet.warnings),
            is_complete=sheet.is_complete,
        )

    # -- read operations -------------------------------------------------------

    def get_profile(self, workbook_profile_id: str) -> WorkbookProfile:
        conn = get_connection(self._database_file)
        try:
            return self._workbook_profiles.require(conn, workbook_profile_id)
        finally:
            conn.close()

    def get_profile_by_content_id(self, content_id: str) -> WorkbookProfile | None:
        conn = get_connection(self._database_file)
        try:
            return self._workbook_profiles.get_by_identity(
                conn,
                content_id=content_id,
                profiler_name=PROFILER_NAME,
                profiler_version=PROFILER_VERSION,
            )
        finally:
            conn.close()

    def list_profiles(
        self, *, status: ProfileStatus | None = None, limit: int = 100, offset: int = 0
    ) -> list[WorkbookProfile]:
        conn = get_connection(self._database_file)
        try:
            return self._workbook_profiles.list(conn, status=status, limit=limit, offset=offset)
        finally:
            conn.close()

    def list_worksheets(self, workbook_profile_id: str) -> list[WorksheetProfile]:
        conn = get_connection(self._database_file)
        try:
            return self._worksheet_profiles.list_by_workbook(conn, workbook_profile_id)
        finally:
            conn.close()

    def list_warnings(self, workbook_profile_id: str) -> list[ProfileWarning]:
        conn = get_connection(self._database_file)
        try:
            return self._warnings.list_by_workbook(conn, workbook_profile_id)
        finally:
            conn.close()


__all__ = [
    "WorkbookProfilingService",
    "BatchProfilingResult",
    "PROFILER_NAME",
    "PROFILER_VERSION",
]
