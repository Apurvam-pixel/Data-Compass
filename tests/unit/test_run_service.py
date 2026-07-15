"""RunService application-service tests (create/start/complete/fail/cancel,
listing, history, summary, and enforcement of lifecycle rules)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.runs import FailureCategory, RunStatus, RunTransitionError
from data_compass.exceptions import NotFoundError
from data_compass.services import RunService
from data_compass.storage import bootstrap_database


class TestRunService(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_file = Path(self._tmp.name) / "db" / "data_compass.db"
        self.addCleanup(self._tmp.cleanup)
        bootstrap_database(self.db_file).close()
        self.svc = RunService(self.db_file)

    def test_create_run_starts_pending(self) -> None:
        run = self.svc.create_run("demo_op")
        self.assertEqual(run.status, RunStatus.PENDING)
        self.assertEqual(run.run_type, "demo_op")

    def test_create_run_records_audit_event(self) -> None:
        run = self.svc.create_run("demo_op")
        history = self.svc.run_history(run.run_id)
        self.assertEqual([e.event_type for e in history], ["run_created"])

    def test_full_lifecycle_create_start_complete(self) -> None:
        run = self.svc.create_run("demo_op")
        started = self.svc.start_run(run.run_id)
        self.assertEqual(started.status, RunStatus.RUNNING)
        completed = self.svc.complete_run(run.run_id, summary={"rows": 10})
        self.assertEqual(completed.status, RunStatus.COMPLETED)
        self.assertEqual(completed.summary, {"rows": 10})

    def test_complete_with_warnings(self) -> None:
        run = self.svc.create_run("demo_op")
        self.svc.start_run(run.run_id)
        completed = self.svc.complete_run(run.run_id, with_warnings=True)
        self.assertEqual(completed.status, RunStatus.COMPLETED_WITH_WARNINGS)

    def test_fail_run_records_failure_info(self) -> None:
        run = self.svc.create_run("demo_op")
        self.svc.start_run(run.run_id)
        failed = self.svc.fail_run(
            run.run_id,
            category=FailureCategory.VALIDATION,
            code="E_BAD_INPUT",
            message="bad input detected",
        )
        self.assertEqual(failed.status, RunStatus.FAILED)
        self.assertIsNotNone(failed.failure)
        self.assertEqual(failed.failure.code, "E_BAD_INPUT")

    def test_cancel_pending_run(self) -> None:
        run = self.svc.create_run("demo_op")
        cancelled = self.svc.cancel_run(run.run_id)
        self.assertEqual(cancelled.status, RunStatus.CANCELLED)

    def test_invalid_transition_raises_and_leaves_state_unchanged(self) -> None:
        run = self.svc.create_run("demo_op")
        with self.assertRaises(RunTransitionError):
            self.svc.complete_run(run.run_id)  # pending -> completed is invalid
        fetched = self.svc.get_run(run.run_id)
        self.assertEqual(fetched.status, RunStatus.PENDING)

    def test_transition_on_terminal_run_raises(self) -> None:
        run = self.svc.create_run("demo_op")
        self.svc.start_run(run.run_id)
        self.svc.complete_run(run.run_id)
        with self.assertRaises(RunTransitionError):
            self.svc.start_run(run.run_id)

    def test_get_run_missing_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.svc.get_run("does-not-exist")

    def test_list_runs_and_run_summary(self) -> None:
        run_a = self.svc.create_run("alpha")
        run_b = self.svc.create_run("beta")
        self.svc.start_run(run_b.run_id)

        all_runs = self.svc.list_runs()
        self.assertEqual({r.run_id for r in all_runs}, {run_a.run_id, run_b.run_id})

        summary = self.svc.run_summary()
        self.assertEqual(summary.get("pending"), 1)
        self.assertEqual(summary.get("running"), 1)

    def test_parent_run_correlation(self) -> None:
        parent = self.svc.create_run("parent_op")
        child = self.svc.create_run("child_op", parent_run_id=parent.run_id)
        self.assertEqual(child.parent_run_id, parent.run_id)

    def test_run_history_reflects_full_lifecycle(self) -> None:
        run = self.svc.create_run("demo_op")
        self.svc.start_run(run.run_id)
        self.svc.fail_run(
            run.run_id, category=FailureCategory.INTERNAL, code="E_BUG", message="bug"
        )
        history = self.svc.run_history(run.run_id)
        self.assertEqual(
            [e.event_type for e in history], ["run_created", "run_started", "run_failed"]
        )


if __name__ == "__main__":
    unittest.main()
