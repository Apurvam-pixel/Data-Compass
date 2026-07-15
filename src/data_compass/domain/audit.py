"""Audit-event domain model.

An audit event records *that the system or a user did something* --
"run X was created", "run X started", "run X failed" -- at a specific
time. Audit events are:

- append-only: once recorded, never edited or deleted;
- system-action-oriented: they describe actions, not data facts;
- lightweight: a stable ID, a type, a timestamp, optional run
  correlation, an actor, and a small structured payload.

Audit events are explicitly **not** the same thing as future
provenance/evidence (Phase 1 Prompt 17). The distinction matters and
must not blur:

- An audit event answers: "what action did the system/user take, and
  when?" (e.g. "run 7f3... transitioned to failed at 09:14 UTC").
- Provenance/evidence (later) answers: "why does this *data fact* exist,
  and where did it come from?" (e.g. "this company's registered address
  came from row 42 of workbook X, worksheet Y, as mapped by schema rule
  Z").

Audit events may reference a run; they do not attempt to explain the
lineage of any data value, and no future subsystem may treat an audit
event log as a substitute for real provenance tracking.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from data_compass.identifiers import new_id, utcnow

#: Default actor recorded when no human/external actor initiated the
#: event (i.e. the system itself performed the action autonomously).
SYSTEM_ACTOR = "system"


@dataclass(frozen=True)
class AuditEvent:
    """A single, immutable, append-only record of a system-level action."""

    event_id: str
    event_type: str
    occurred_at: datetime
    run_id: str | None = None
    actor: str = SYSTEM_ACTOR
    payload: dict[str, Any] = field(default_factory=dict)


def new_audit_event(
    event_type: str,
    *,
    run_id: str | None = None,
    actor: str = SYSTEM_ACTOR,
    payload: dict[str, Any] | None = None,
) -> AuditEvent:
    """Construct a new :class:`AuditEvent` with a fresh stable ID and the
    current UTC timestamp.

    Event IDs are random (``new_id()``), not content-derived: two
    otherwise-identical events (e.g. two "run_started" events for two
    different runs happening in the same millisecond) must never collide
    or be treated as the same event.
    """
    return AuditEvent(
        event_id=new_id(),
        event_type=event_type,
        occurred_at=utcnow(),
        run_id=run_id,
        actor=actor,
        payload=payload or {},
    )


__all__ = ["AuditEvent", "new_audit_event", "SYSTEM_ACTOR"]
