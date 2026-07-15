"""Domain layer: framework-free domain models.

Prompt 1 left this package empty. Prompt 2 introduces the first real
domain concepts -- processing runs (``runs``) and audit events
(``audit``) -- as the foundation later prompts build on. Source files,
raw records, master entities, classifications, evidence, and review
cases are deliberately not modeled yet; see docs/DOMAIN_VOCABULARY.md for
their intended meaning and docs/PHASE_1_ROADMAP.md for when each arrives.

Nothing in this package imports SQL, the file system, or any
infrastructure concern. Persistence lives in ``data_compass.storage``;
orchestration lives in ``data_compass.services``.
"""

from __future__ import annotations

from data_compass.domain.audit import AuditEvent, new_audit_event
from data_compass.domain.runs import (
    FailureCategory,
    FailureInfo,
    ProcessingRun,
    RunStatus,
    RunTransitionError,
    is_terminal,
    validate_transition,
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
]
