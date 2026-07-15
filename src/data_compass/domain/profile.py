"""Workbook structural-profile domain models (Prompt 4).

Framework-free, like the rest of ``data_compass.domain``: no SQL, no
file I/O, no ZIP/XML parsing. Persistence lives in
``data_compass.storage``; the actual format-detection and OOXML
structural reading logic lives in ``data_compass.infra``; orchestration
lives in ``data_compass.services.workbook_profiling_service``.

See docs/WORKBOOK_PROFILING.md for the full design write-up (reader
strategy, reported-vs-observed dimensions, safety model, profiler
versioning).

Core principle (Prompt 4): a structural profile records the *shape* of a
piece of content -- sheet count/names/visibility, cell/formula/merge/
hyperlink counts, hidden rows/columns -- never its business meaning and
never its full cell contents. Raw ingestion of actual cell values is
explicitly out of scope until Prompts 6-7 (see docs/CAPABILITY_BOUNDARIES.md).

Profile identity is ``(content_id, profiler_name, profiler_version)``,
not a path -- see ``data_compass.storage.workbook_profile_repository``
for how this is made deterministic and therefore idempotent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class DetectedFormat(str, Enum):
    """The physical/container format actually detected, independent of
    the declared file extension (see docs/WORKBOOK_PROFILING.md "Format
    identification"). Extension is a hint, never proof."""

    OOXML_XLSX = "ooxml_xlsx"
    """A ZIP container with the required OOXML parts and a non-macro
    workbook content type -- a plausible ``.xlsx`` package."""

    OOXML_XLSM = "ooxml_xlsm"
    """A ZIP container with the required OOXML parts and a macro-enabled
    workbook content type (and/or a ``xl/vbaProject.bin`` member) -- a
    plausible ``.xlsm`` package. Macros are never executed or extracted
    as code; only their *presence* is recorded."""

    LEGACY_XLS = "legacy_xls"
    """An OLE/Compound File Binary (CFB) signature paired with a ``.xls``
    extension -- the legacy binary Excel format. Prompt 4 has no safe
    reader for this format (see "Format support matrix" in
    docs/WORKBOOK_PROFILING.md); it is detected and preserved, never
    parsed."""

    DELIMITED_TEXT = "delimited_text"
    """A ``.csv`` (or similar) file that looks like delimited text, not a
    workbook container at all. Full CSV structural profiling is
    deliberately deferred (see docs/WORKBOOK_PROFILING.md "CSV policy")."""

    POSSIBLY_ENCRYPTED = "possibly_encrypted"
    """An OLE/CFB signature paired with a ``.xlsx``/``.xlsm`` extension --
    the standard container shape for a password-protected/encrypted
    OOXML package (MS-OFFCRYPTO wraps the real ZIP inside a CFB
    ``EncryptedPackage`` stream). Documented as a strong heuristic, not a
    forensic certainty -- see docs/WORKBOOK_PROFILING.md."""

    INVALID_ZIP = "invalid_zip"
    """The file has a ZIP-like extension/signature but is not a valid ZIP
    archive (truncated, corrupted, or not actually a ZIP)."""

    ZIP_NOT_OOXML = "zip_not_ooxml"
    """A structurally valid ZIP archive that is missing required OOXML
    parts (``[Content_Types].xml`` / ``xl/workbook.xml``) -- e.g. an
    arbitrary ZIP file, or a different OOXML document type, renamed to
    look like a workbook."""

    UNKNOWN = "unknown"
    """Neither a recognizable ZIP/OOXML nor OLE/CFB signature, and not
    plausible delimited text either."""


class ProfileStatus(str, Enum):
    """Centralized structural-profiling outcome. See
    docs/WORKBOOK_PROFILING.md "Profile status model" -- every profiling
    attempt ends in exactly one of these, never an arbitrary ad hoc
    string."""

    PENDING = "pending"
    """Created but not yet attempted (mirrors ``RunStatus.PENDING`` --
    not currently produced by the synchronous Prompt 4 service, but
    reserved for a future asynchronous/queued profiling path)."""

    COMPLETED = "completed"
    """Structural profiling completed with no warnings."""

    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    """Structural profiling completed, but one or more non-fatal
    structural anomalies were recorded (see ``ProfileWarning``)."""

    UNSUPPORTED = "unsupported"
    """The detected format has no safe reader in this environment (e.g.
    legacy ``.xls``). Truthfully recorded rather than silently skipped or
    falsely claimed as profiled."""

    FAILED = "failed"
    """Profiling could not complete: malformed/corrupt container, missing
    required parts, or an unexpected error. See ``error_count`` and the
    associated ``ProfileWarning`` rows for safe diagnostic detail."""

    BLOCKED_ENCRYPTED = "blocked_encrypted"
    """The workbook appears to be password-protected/encrypted; Data
    Compass never attempts to bypass this. Recorded for future human
    review, not retried automatically."""

    DEFERRED = "deferred"
    """The content is not a workbook container at all (e.g. CSV) and full
    structural profiling is deliberately deferred to a later boundary --
    see docs/WORKBOOK_PROFILING.md "CSV policy"."""


class SheetVisibility(str, Enum):
    """Worksheet visibility state, as declared in workbook.xml's
    ``<sheet state="...">`` attribute (absent means visible)."""

    VISIBLE = "visible"
    HIDDEN = "hidden"
    VERY_HIDDEN = "very_hidden"


@dataclass(frozen=True)
class ProfileWarning:
    """A single bounded, structured diagnostic finding.

    Deliberately mirrors the ``FailureInfo`` safety discipline from
    Prompt 2 (see ``data_compass.domain.runs.FailureInfo``): a stable
    ``code``, a safe human-readable ``message``, and small structured
    ``context`` -- never raw stack traces or unbounded workbook content.
    """

    warning_id: str
    workbook_profile_id: str
    code: str
    message: str
    occurred_at: datetime
    context: dict[str, Any] = field(default_factory=dict)
    worksheet_profile_id: str | None = None


@dataclass(frozen=True)
class WorksheetProfile:
    """Structural profile of a single worksheet within a workbook
    profile. Never stores cell business content -- only counts, bounds,
    and flags (see module docstring "Core principle")."""

    worksheet_profile_id: str
    workbook_profile_id: str
    sheet_index: int
    sheet_name: str
    visibility: SheetVisibility
    is_empty: bool
    internal_sheet_ref: str | None = None
    reported_dimension: str | None = None
    reported_max_row: int | None = None
    reported_max_column: int | None = None
    observed_max_row: int | None = None
    observed_max_column: int | None = None
    non_empty_cell_count: int | None = None
    populated_row_count: int | None = None
    merged_range_count: int = 0
    formula_cell_count: int = 0
    hyperlink_count: int = 0
    comment_count: int | None = None
    hidden_row_count: int = 0
    hidden_column_count: int = 0
    warning_count: int = 0
    is_complete: bool = True
    """False if this worksheet's profile is known-partial (e.g. a
    structural limitation was hit while scanning it) -- see
    docs/WORKBOOK_PROFILING.md "Known limitations"."""


@dataclass(frozen=True)
class WorkbookProfile:
    """Workbook-level structural profile: one row per (content_id,
    profiler_name, profiler_version) -- see module docstring "Profile
    identity"."""

    workbook_profile_id: str
    content_id: str
    profiler_name: str
    profiler_version: str
    declared_extension: str
    detected_format: DetectedFormat
    extension_format_agree: bool
    status: ProfileStatus
    profiling_run_id: str
    profiled_at: datetime
    reader_backend: str | None = None
    sheet_count: int | None = None
    visible_sheet_count: int | None = None
    hidden_sheet_count: int | None = None
    very_hidden_sheet_count: int | None = None
    defined_name_count: int | None = None
    external_link_count: int | None = None
    has_macros: bool | None = None
    workbook_protected: bool | None = None
    calc_mode: str | None = None
    date_system: str | None = None
    warning_count: int = 0
    error_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


__all__ = [
    "DetectedFormat",
    "ProfileStatus",
    "SheetVisibility",
    "ProfileWarning",
    "WorksheetProfile",
    "WorkbookProfile",
]
