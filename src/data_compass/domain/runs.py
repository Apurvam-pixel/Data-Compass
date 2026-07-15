"""Processing run domain model and lifecycle state machine.

A *processing run* is a durable record of one execution of a Data
Compass operation (e.g. source discovery, ingestion, normalization,
entity resolution -- none of which are implemented yet; this module only
defines the shape every future operation will use to record its own
execution).

This module is intentionally framework-free: no SQL, no file I/O. It
defines the domain concept and the rules that govern it. Persistence
lives in ``data_compass.storage.runs_repository``; orchestration lives in
``data_compass.services.run_service``. See docs/ARCHITECTURE.md for the
full layering rationale.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from data_compass.exceptions import DataCompassError


class RunStatus(str, Enum):
    """Lifecycle states a processing run can occupy.

    String-valued so persisted/serialized representations are stable,
    human-readable, and do not depend on enum member ordering.
    """

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


#: States from which no further transition is permitted. Once a run
#: reaches one of these, its outcome is final and it may only ever be
#: read, never mutated back toward pending/running.
TERMINAL_STATUSES: frozenset[RunStatus] = frozenset(
    {
        RunStatus.COMPLETED,
        RunStatus.COMPLETED_WITH_WARNINGS,
        RunStatus.FAILED,
        RunStatus.CANCELLED,
        RunStatus.INTERRUPTED,
    }
)

#: The single centralized transition table. Every lifecycle rule in the
#: system must route through this table (via ``validate_transition``)
#: rather than checking/branching on status strings ad hoc elsewhere.
_VALID_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.PENDING: frozenset({RunStatus.RUNNING, RunStatus.CANCELLED}),
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.COMPLETED,
            RunStatus.COMPLETED_WITH_WARNINGS,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
            RunStatus.INTERRUPTED,
        }
    ),
    # Terminal states permit no further transitions.
    RunStatus.COMPLETED: frozenset(),
    RunStatus.COMPLETED_WITH_WARNINGS: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.CANCELLED: frozenset(),
    RunStatus.INTERRUPTED: frozenset(),
}


def is_terminal(status: RunStatus) -> bool:
    """Return whether ``status`` is a terminal (final) lifecycle state."""
    return status in TERMINAL_STATUSES


class RunTransitionError(DataCompassError):
    """Raised when a requested run lifecycle transition is not permitted."""


def validate_transition(current: RunStatus, target: RunStatus) -> None:
    """Raise :class:`RunTransitionError` unless ``current -> target`` is a
    permitted lifecycle transition.

    This is the single source of truth for run lifecycle rules. Services,
    repositories, and the CLI must all call this rather than re-deriving
    the rules themselves, so the rules can never drift out of sync across
    the codebase.
    """
    allowed = _VALID_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise RunTransitionError(
            f"Cannot transition processing run from {current.value!r} to {target.value!r}.",
            details={
                "current_status": current.value,
                "requested_status": target.value,
                "allowed_next_statuses": sorted(s.value for s in allowed),
            },
        )


class FailureCategory(str, Enum):
    """Broad classification of why a processing run failed.

    This is a *safe, coarse* category suitable for persistence and display
    -- not a substitute for full exception detail, which stays in
    application logs (see docs/DECISIONS.md and docs/ARCHITECTURE.md,
    "Failure model").
    """

    VALIDATION = "validation"
    """Expected business-rule/validation failure (bad input, rule
    violation) -- not a bug, and usually the user's or data's fault."""

    OPERATIONAL = "operational"
    """Recoverable operational failure (e.g. a locked file, a transient
    I/O error, a missing but expected resource) -- retryable in principle."""

    INTERNAL = "internal"
    """Unexpected internal failure (a bug, an invariant violation) --
    needs investigation; full detail belongs in logs, not necessarily in
    user-facing output."""


@dataclass(frozen=True)
class FailureInfo:
    """Safe, persistable summary of why a processing run failed.

    Deliberately excludes raw stack traces and unbounded exception
    internals -- see docs/DATA_INVARIANTS.md / docs/ARCHITECTURE.md
    "Failure model" for why. Application logs may retain full technical
    detail; this record must never be assumed to contain secrets or raw
    source data.
    """

    category: FailureCategory
    code: str
    message: str
    occurred_at: datetime
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProcessingRun:
    """An immutable snapshot of a processing run at a point in time.

    Instances are snapshots, not live mutable objects: a lifecycle
    transition produces a *new* ``ProcessingRun`` (see
    ``data_compass.services.run_service``) rather than mutating one in
    place, so callers never hold a stale-but-seemingly-valid reference.
    """

    run_id: str
    run_type: str
    status: RunStatus
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None
    parent_run_id: str | None = None
    context: dict[str, Any] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    failure: FailureInfo | None = None

    @property
    def is_terminal(self) -> bool:
        return is_terminal(self.status)

    def with_transition(
        self,
        target: RunStatus,
        *,
        at: datetime,
        summary: dict[str, Any] | None = None,
        metrics: dict[str, Any] | None = None,
        failure: FailureInfo | None = None,
    ) -> "ProcessingRun":
        """Return a new ``ProcessingRun`` reflecting a validated transition
        to ``target``. Raises :class:`RunTransitionError` if not permitted.

        This is the only sanctioned way to change a run's status; it
        always re-validates against the centralized transition table.
        """
        validate_transition(self.status, target)

        started_at = self.started_at
        if target is RunStatus.RUNNING and started_at is None:
            started_at = at

        completed_at = self.completed_at
        if is_terminal(target):
            completed_at = at

        return ProcessingRun(
            run_id=self.run_id,
            run_type=self.run_type,
            status=target,
            created_at=self.created_at,
            started_at=started_at,
            completed_at=completed_at,
            updated_at=at,
            parent_run_id=self.parent_run_id,
            context=self.context,
            summary={**self.summary, **(summary or {})},
            metrics={**self.metrics, **(metrics or {})},
            failure=failure if failure is not None else self.failure,
        )


__all__ = [
    "RunStatus",
    "TERMINAL_STATUSES",
    "is_terminal",
    "RunTransitionError",
    "validate_transition",
    "FailureCategory",
    "FailureInfo",
    "ProcessingRun",
]
