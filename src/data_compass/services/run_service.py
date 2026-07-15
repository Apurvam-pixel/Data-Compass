"""Application service for processing-run lifecycle management.

This is the service/use-case boundary required by Prompt 2: the CLI (and
any future admin interface or Phase 2 integration) calls methods on
``RunService`` rather than talking to ``RunRepository``/SQLite directly.
Lifecycle rules (``data_compass.domain.runs.validate_transition``) are
enforced exactly once, here -- not re-implemented in the CLI and not
re-implemented in storage.

Connection/transaction ownership: each ``RunService`` method opens its
own connection, does its work inside exactly one
``data_compass.storage.transaction`` block, and closes the connection
before returning. Callers never receive a connection or need to manage
one. This keeps the transaction policy from Prompt 2 (see
docs/ARCHITECTURE.md) simple and impossible to misuse from the outside.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from data_compass.domain.audit import new_audit_event
from data_compass.domain.runs import (
    FailureCategory,
    FailureInfo,
    ProcessingRun,
    RunStatus,
)
from data_compass.identifiers import new_id, utcnow
from data_compass.logging import get_logger
from data_compass.storage.audit_repository import AuditEventRepository
from data_compass.storage.database import get_connection, transaction
from data_compass.storage.runs_repository import DEFAULT_LIST_LIMIT, RunRepository

logger = get_logger(__name__)


class RunService:
    """Application service for creating and progressing processing runs."""

    def __init__(self, database_file: Path) -> None:
        self._database_file = database_file
        self._runs = RunRepository()
        self._events = AuditEventRepository()

    # -- lifecycle operations -------------------------------------------------

    def create_run(
        self,
        run_type: str,
        *,
        context: dict[str, Any] | None = None,
        parent_run_id: str | None = None,
    ) -> ProcessingRun:
        """Create a new processing run in PENDING status.

        ``context`` should be a small, JSON-serializable snapshot of
        whatever configuration/parameters are sufficient to audit what
        this run was asked to do -- not a dump of the entire application
        configuration, and never secrets.
        """
        now = utcnow()
        run = ProcessingRun(
            run_id=new_id(),
            run_type=run_type,
            status=RunStatus.PENDING,
            created_at=now,
            updated_at=now,
            parent_run_id=parent_run_id,
            context=context or {},
        )

        conn = get_connection(self._database_file)
        try:
            with transaction(conn):
                self._runs.create(conn, run)
                self._events.append(
                    conn,
                    new_audit_event(
                        "run_created",
                        run_id=run.run_id,
                        payload={"run_type": run.run_type, "parent_run_id": parent_run_id},
                    ),
                )
            logger.info("Created processing run %s (%s)", run.run_id, run.run_type)
            return run
        finally:
            conn.close()

    def start_run(self, run_id: str) -> ProcessingRun:
        return self._transition(
            run_id,
            RunStatus.RUNNING,
            event_type="run_started",
        )

    def complete_run(
        self,
        run_id: str,
        *,
        summary: dict[str, Any] | None = None,
        with_warnings: bool = False,
    ) -> ProcessingRun:
        target = RunStatus.COMPLETED_WITH_WARNINGS if with_warnings else RunStatus.COMPLETED
        return self._transition(
            run_id,
            target,
            event_type="run_completed",
            summary=summary,
        )

    def fail_run(
        self,
        run_id: str,
        *,
        category: FailureCategory,
        code: str,
        message: str,
        context: dict[str, Any] | None = None,
    ) -> ProcessingRun:
        failure = FailureInfo(
            category=category,
            code=code,
            message=message,
            occurred_at=utcnow(),
            context=context or {},
        )
        return self._transition(
            run_id,
            RunStatus.FAILED,
            event_type="run_failed",
            failure=failure,
        )

    def cancel_run(self, run_id: str) -> ProcessingRun:
        return self._transition(run_id, RunStatus.CANCELLED, event_type="run_cancelled")

    def mark_interrupted(self, run_id: str) -> ProcessingRun:
        """Mark a run interrupted (e.g. detected at startup as having been
        left RUNNING when the previous process ended abnormally). Not
        wired into any CLI command yet -- reserved for future
        recovery/resume logic (Prompt 21)."""
        return self._transition(run_id, RunStatus.INTERRUPTED, event_type="run_interrupted")

    def _transition(
        self,
        run_id: str,
        target: RunStatus,
        *,
        event_type: str,
        summary: dict[str, Any] | None = None,
        failure: FailureInfo | None = None,
    ) -> ProcessingRun:
        conn = get_connection(self._database_file)
        try:
            with transaction(conn):
                current = self._runs.require(conn, run_id)
                updated = current.with_transition(
                    target, at=utcnow(), summary=summary, failure=failure
                )
                self._runs.update(conn, updated)
                payload: dict[str, Any] = {
                    "from_status": current.status.value,
                    "to_status": target.value,
                }
                if failure is not None:
                    payload["failure_category"] = failure.category.value
                    payload["failure_code"] = failure.code
                self._events.append(
                    conn,
                    new_audit_event(event_type, run_id=run_id, payload=payload),
                )
            logger.info("Processing run %s transitioned to %s", run_id, target.value)
            return updated
        finally:
            conn.close()

    # -- read operations -------------------------------------------------------

    def get_run(self, run_id: str) -> ProcessingRun:
        conn = get_connection(self._database_file)
        try:
            return self._runs.require(conn, run_id)
        finally:
            conn.close()

    def list_runs(
        self,
        *,
        status: RunStatus | None = None,
        run_type: str | None = None,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[ProcessingRun]:
        conn = get_connection(self._database_file)
        try:
            return self._runs.list(
                conn, status=status, run_type=run_type, limit=limit, offset=offset
            )
        finally:
            conn.close()

    def run_history(self, run_id: str) -> list[Any]:
        """Return the audit-event history for a single run, oldest first."""
        conn = get_connection(self._database_file)
        try:
            return self._events.list_for_run(conn, run_id)
        finally:
            conn.close()

    def run_summary(self) -> dict[str, int]:
        """Return a status -> count summary across all runs, computed with
        a single bounded aggregate query (see
        docs/ARCHITECTURE.md "Performance and scale discipline")."""
        conn = get_connection(self._database_file)
        try:
            return self._runs.count_by_status(conn)
        finally:
            conn.close()


__all__ = ["RunService"]
