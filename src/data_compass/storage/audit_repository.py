"""Storage boundary for audit events.

Mirrors the design of ``runs_repository.py``: this is the only module
allowed to write raw SQL against ``audit_events``. Deliberately exposes
**no update or delete method** -- append-only is enforced at the API
surface, not just by convention. If a future prompt genuinely needs to
correct a bad audit event, that must be a new, explicit, documented
capability (e.g. a compensating "event superseded" record), not a method
added here.

See ``data_compass.domain.audit`` for the distinction between audit
events (what happened) and future provenance/evidence (why a data fact
exists) -- that distinction must not be blurred by adding provenance-like
fields to this table.
"""

from __future__ import annotations

import json
import sqlite3

from data_compass.domain.audit import AuditEvent
from data_compass.identifiers import parse_utc_iso

DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 1000


def _row_to_event(row: sqlite3.Row) -> AuditEvent:
    return AuditEvent(
        event_id=row["event_id"],
        event_type=row["event_type"],
        occurred_at=parse_utc_iso(row["occurred_at"]),
        run_id=row["run_id"],
        actor=row["actor"],
        payload=json.loads(row["payload_json"] or "{}"),
    )


class AuditEventRepository:
    """SQLite-backed, append-only persistence for :class:`AuditEvent`."""

    def append(self, conn: sqlite3.Connection, event: AuditEvent) -> None:
        """Insert a new audit event. There is intentionally no
        corresponding update/delete method on this class."""
        conn.execute(
            """
            INSERT INTO audit_events (
                event_id, event_type, occurred_at, run_id, actor, payload_json
            )
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (
                event.event_id,
                event.event_type,
                event.occurred_at.isoformat(),
                event.run_id,
                event.actor,
                json.dumps(event.payload),
            ),
        )

    def list_for_run(
        self, conn: sqlite3.Connection, run_id: str, *, limit: int = DEFAULT_LIST_LIMIT
    ) -> list[AuditEvent]:
        """List events for a specific run, oldest first (natural narrative
        order for reading a run's history), bounded by ``limit``."""
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM audit_events
            WHERE run_id = ?
            ORDER BY occurred_at ASC
            LIMIT ?;
            """,
            (run_id, bounded_limit),
        ).fetchall()
        return [_row_to_event(row) for row in rows]

    def list_recent(
        self, conn: sqlite3.Connection, *, limit: int = DEFAULT_LIST_LIMIT
    ) -> list[AuditEvent]:
        """List the most recent events system-wide, newest first, bounded
        by ``limit`` (never an unbounded scan; see
        docs/ARCHITECTURE.md "Performance and scale discipline")."""
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        rows = conn.execute(
            """
            SELECT * FROM audit_events
            ORDER BY occurred_at DESC
            LIMIT ?;
            """,
            (bounded_limit,),
        ).fetchall()
        return [_row_to_event(row) for row in rows]


__all__ = ["AuditEventRepository", "DEFAULT_LIST_LIMIT", "MAX_LIST_LIMIT"]
