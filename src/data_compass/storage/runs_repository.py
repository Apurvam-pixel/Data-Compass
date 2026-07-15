"""Storage boundary for processing runs.

This module is the *only* place in Data Compass allowed to write raw SQL
against the ``processing_runs`` table. Domain code
(``data_compass.domain.runs``) and service code
(``data_compass.services.run_service``) depend on the methods defined
here, never on SQL strings of their own -- this is the "storage
boundary" required by Prompt 2 (see docs/ARCHITECTURE.md).

Design note (see docs/DECISIONS.md): this is a concrete repository
class, not a ``typing.Protocol``/ABC pair with a separate interface.
There is exactly one storage backend (SQLite) and introducing a formal
interface for a single implementation would be abstraction for its own
sake. If Data Compass ever needs a second backend, the public method
signatures on ``RunRepository`` already define the contract a
``Protocol`` would extract at that point -- this class *is* the
contract today.

Every method takes an already-open ``sqlite3.Connection`` and does not
manage transactions or connection lifetime itself -- that is owned by
the service layer (see ``data_compass.services.run_service`` and the
transaction policy in ``data_compass.storage.database``).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from data_compass.domain.runs import FailureCategory, FailureInfo, ProcessingRun, RunStatus
from data_compass.identifiers import parse_utc_iso, utcnow_iso
from data_compass.exceptions import NotFoundError

#: Default and maximum row counts for list operations, so a future large
#: run history can never be accidentally loaded into memory in full (see
#: docs/ARCHITECTURE.md "Performance and scale discipline").
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 500


def _row_to_run(row: sqlite3.Row) -> ProcessingRun:
    failure: FailureInfo | None = None
    if row["failure_category"] is not None:
        failure = FailureInfo(
            category=FailureCategory(row["failure_category"]),
            code=row["failure_code"],
            message=row["failure_message"],
            occurred_at=parse_utc_iso(row["failure_occurred_at"]),
            context=json.loads(row["failure_context_json"] or "{}"),
        )

    return ProcessingRun(
        run_id=row["run_id"],
        run_type=row["run_type"],
        status=RunStatus(row["status"]),
        created_at=parse_utc_iso(row["created_at"]),
        started_at=parse_utc_iso(row["started_at"]) if row["started_at"] else None,
        completed_at=parse_utc_iso(row["completed_at"]) if row["completed_at"] else None,
        updated_at=parse_utc_iso(row["updated_at"]) if row["updated_at"] else None,
        parent_run_id=row["parent_run_id"],
        context=json.loads(row["context_json"] or "{}"),
        summary=json.loads(row["summary_json"] or "{}"),
        metrics=json.loads(row["metrics_json"] or "{}"),
        failure=failure,
    )


class RunRepository:
    """SQLite-backed persistence for :class:`ProcessingRun`."""

    def create(self, conn: sqlite3.Connection, run: ProcessingRun) -> None:
        """Insert a brand-new processing run row.

        Callers are expected to wrap this (and any related writes, such
        as an initial audit event) in a single
        ``data_compass.storage.transaction`` block.
        """
        conn.execute(
            """
            INSERT INTO processing_runs (
                run_id, run_type, status, parent_run_id,
                context_json, summary_json, metrics_json,
                failure_category, failure_code, failure_message,
                failure_context_json, failure_occurred_at,
                created_at, started_at, completed_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                run.run_id,
                run.run_type,
                run.status.value,
                run.parent_run_id,
                json.dumps(run.context),
                json.dumps(run.summary),
                json.dumps(run.metrics),
                run.failure.category.value if run.failure else None,
                run.failure.code if run.failure else None,
                run.failure.message if run.failure else None,
                json.dumps(run.failure.context) if run.failure else None,
                run.failure.occurred_at.isoformat() if run.failure else None,
                run.created_at.isoformat(),
                run.started_at.isoformat() if run.started_at else None,
                run.completed_at.isoformat() if run.completed_at else None,
                (run.updated_at or run.created_at).isoformat(),
            ),
        )

    def update(self, conn: sqlite3.Connection, run: ProcessingRun) -> None:
        """Persist a run snapshot produced by ``ProcessingRun.with_transition``.

        Writes the full row rather than a partial patch: ``ProcessingRun``
        is treated as an immutable snapshot end-to-end (domain -> storage),
        so there is never a partially-updated in-memory/on-disk mismatch
        to reason about.
        """
        conn.execute(
            """
            UPDATE processing_runs SET
                status = ?,
                context_json = ?,
                summary_json = ?,
                metrics_json = ?,
                failure_category = ?,
                failure_code = ?,
                failure_message = ?,
                failure_context_json = ?,
                failure_occurred_at = ?,
                started_at = ?,
                completed_at = ?,
                updated_at = ?
            WHERE run_id = ?;
            """,
            (
                run.status.value,
                json.dumps(run.context),
                json.dumps(run.summary),
                json.dumps(run.metrics),
                run.failure.category.value if run.failure else None,
                run.failure.code if run.failure else None,
                run.failure.message if run.failure else None,
                json.dumps(run.failure.context) if run.failure else None,
                run.failure.occurred_at.isoformat() if run.failure else None,
                run.started_at.isoformat() if run.started_at else None,
                run.completed_at.isoformat() if run.completed_at else None,
                (run.updated_at or utcnow_iso()),
                run.run_id,
            ),
        )
        rows_changed = conn.execute("SELECT changes();").fetchone()[0]
        if rows_changed == 0:
            # Defensive: UPDATE affecting zero rows means the run_id did not
            # exist. This should not happen through the service layer (which
            # always reads-before-writing), but never fail silently.
            raise NotFoundError(
                f"No processing run found with run_id={run.run_id!r} to update.",
                details={"run_id": run.run_id},
            )

    def get(self, conn: sqlite3.Connection, run_id: str) -> ProcessingRun | None:
        row = conn.execute(
            "SELECT * FROM processing_runs WHERE run_id = ?;", (run_id,)
        ).fetchone()
        return _row_to_run(row) if row is not None else None

    def require(self, conn: sqlite3.Connection, run_id: str) -> ProcessingRun:
        """Like :meth:`get`, but raises :class:`NotFoundError` instead of
        returning ``None`` -- for call sites where a missing run is a
        genuine error, not an expected case to branch on."""
        run = self.get(conn, run_id)
        if run is None:
            raise NotFoundError(
                f"No processing run found with run_id={run_id!r}.",
                details={"run_id": run_id},
            )
        return run

    def list(
        self,
        conn: sqlite3.Connection,
        *,
        status: RunStatus | None = None,
        run_type: str | None = None,
        limit: int = DEFAULT_LIST_LIMIT,
        offset: int = 0,
    ) -> list[ProcessingRun]:
        """List runs, newest first, bounded by ``limit`` (capped at
        :data:`MAX_LIST_LIMIT` regardless of what is requested, so a
        future caller cannot accidentally request an unbounded scan)."""
        bounded_limit = max(1, min(limit, MAX_LIST_LIMIT))
        clauses: list[str] = []
        params: list[Any] = []

        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)
        if run_type is not None:
            clauses.append("run_type = ?")
            params.append(run_type)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.extend([bounded_limit, offset])

        rows = conn.execute(
            f"""
            SELECT * FROM processing_runs
            {where}
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?;
            """,
            params,
        ).fetchall()
        return [_row_to_run(row) for row in rows]

    def count_by_status(self, conn: sqlite3.Connection) -> dict[str, int]:
        """Return a status -> count summary using a single aggregate query
        (never loads individual run rows), for machine-readable status."""
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM processing_runs GROUP BY status;"
        ).fetchall()
        return {row["status"]: row["n"] for row in rows}


__all__ = ["RunRepository", "DEFAULT_LIST_LIMIT", "MAX_LIST_LIMIT"]
