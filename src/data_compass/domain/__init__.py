"""Domain layer: framework-free domain models.

Prompt 2 introduced processing runs (``runs``) and audit events
(``audit``). Prompt 3 added the source-custody model (``source``):
source roots, content identity, source observations, and archive
objects. Prompt 4 adds structural workbook/worksheet profiling
(``profile``). See docs/DOMAIN_VOCABULARY.md for canonical term
definitions and docs/PHASE_1_ROADMAP.md for when remaining concepts
arrive.

Nothing in this package imports SQL, the file system, or any
infrastructure concern. Persistence lives in ``data_compass.storage``;
filesystem/hashing/archiving/format-detection concerns live in
``data_compass.infra``; orchestration lives in ``data_compass.services``.
"""

from __future__ import annotations

from data_compass.domain.audit import AuditEvent, new_audit_event
from data_compass.domain.profile import (
    DetectedFormat,
    ProfileStatus,
    ProfileWarning,
    SheetVisibility,
    WorkbookProfile,
    WorksheetProfile,
)
from data_compass.domain.runs import (
    FailureCategory,
    FailureInfo,
    ProcessingRun,
    RunStatus,
    RunTransitionError,
    is_terminal,
    validate_transition,
)
from data_compass.domain.source import (
    ArchiveObject,
    ArchiveStatus,
    ContentObject,
    FileClassification,
    ObservationOutcome,
    SourceObservation,
    SourceRoot,
)

__all__ = [
    "ProcessingRun",
    "RunStatus",
    "RunTransitionError",
    "FailureCategory",
    "FailureInfo",
    "is_terminal",
    "validate_transition",
    "AuditEvent",
    "new_audit_event",
    "SourceRoot",
    "ContentObject",
    "SourceObservation",
    "ArchiveObject",
    "FileClassification",
    "ObservationOutcome",
    "ArchiveStatus",
    "DetectedFormat",
    "ProfileStatus",
    "SheetVisibility",
    "ProfileWarning",
    "WorkbookProfile",
    "WorksheetProfile",
]
