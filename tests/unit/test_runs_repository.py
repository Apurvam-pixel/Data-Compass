"""RunRepository storage-boundary tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.runs import ProcessingRun, RunStatus
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import new_id, utcnow
from data_compass.storage import bootstrap_database, get_connection, transaction
from data_compass.storage.runs_repository import RunRepository


class TestRunRepository(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_file = Path(self._tmp.name) / "db" / "data_compass.db"
        self.addCleanup(self._tmp.cleanup)
        bootstrap_database(self.db_file).close()
        self.conn = get_connection(self.db_file)
        self.addCleanup(self.conn.close)
        self.repo = RunRepository()

    def make_run(self, **overrides: object) -> ProcessingRun:
        defaults: dict[str, object] = dict(
            run_id=new_id(), run_type="demo", status=RunStatus.PENDING, created_at=utcnow()
        )
        defaults.update(overrides)
        return ProcessingRun(**defaults)  # type: ignore[arg-type]

    def test_create_and_get(self) -> None:
        run = self.make_run()
        with transaction(self.conn):
            self.repo.create(self.conn, run)
        fetched = self.repo.get(self.conn, run.run_id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.run_id, run.run_id)
        self.assertEqual(fetched.status, RunStatus.PENDING)

    def test_get_missing_returns_none(self) -> None:
        self.assertIsNone(self.repo.get(self.conn, "does-not-exist"))

    def test_require_missing_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.repo.require(self.conn, "does-not-exist")

    def test_update_persists_transition(self) -> None:
        run = self.make_run()
        with transaction(self.conn):
            self.repo.create(self.conn, run)
        updated = run.with_transition(RunStatus.RUNNING, at=utcnow())
        with transaction(self.conn):
            self.repo.update(self.conn, updated)
        fetched = self.repo.get(self.conn, run.run_id)
        self.assertEqual(fetched.status, RunStatus.RUNNING)
        self.assertIsNotNone(fetched.started_at)

    def test_update_missing_run_raises_not_found(self) -> None:
        run = self.make_run()
        with self.assertRaises(NotFoundError):
            with transaction(self.conn):
                self.repo.update(self.conn, run)

    def test_list_filters_by_status(self) -> None:
        pending = self.make_run()
        to_be_running = self.make_run()
        with transaction(self.conn):
            self.repo.create(self.conn, pending)
            self.repo.create(self.conn, to_be_running)
        running = to_be_running.with_transition(RunStatus.RUNNING, at=utcnow())
        with transaction(self.conn):
            self.repo.update(self.conn, running)

        pending_only = self.repo.list(self.conn, status=RunStatus.PENDING)
        self.assertEqual(len(pending_only), 1)
        self.assertEqual(pending_only[0].run_id, pending.run_id)

        running_only = self.repo.list(self.conn, status=RunStatus.RUNNING)
        self.assertEqual(len(running_only), 1)
        self.assertEqual(running_only[0].run_id, to_be_running.run_id)

    def test_list_filters_by_run_type(self) -> None:
        with transaction(self.conn):
            self.repo.create(self.conn, self.make_run(run_type="alpha"))
            self.repo.create(self.conn, self.make_run(run_type="beta"))
        alpha_runs = self.repo.list(self.conn, run_type="alpha")
        self.assertEqual(len(alpha_runs), 1)
        self.assertEqual(alpha_runs[0].run_type, "alpha")

    def test_list_respects_limit_and_caps_at_max(self) -> None:
        with transaction(self.conn):
            for _ in range(5):
                self.repo.create(self.conn, self.make_run())
        limited = self.repo.list(self.conn, limit=2)
        self.assertEqual(len(limited), 2)

        from data_compass.storage.runs_repository import MAX_LIST_LIMIT

        over_requested = self.repo.list(self.conn, limit=MAX_LIST_LIMIT + 1000)
        self.assertLessEqual(len(over_requested), MAX_LIST_LIMIT)

    def test_list_orders_newest_first(self) -> None:
        import time

        first = self.make_run()
        with transaction(self.conn):
            self.repo.create(self.conn, first)
        time.sleep(0.01)
        second = self.make_run()
        with transaction(self.conn):
            self.repo.create(self.conn, second)

        results = self.repo.list(self.conn)
        self.assertEqual(results[0].run_id, second.run_id)
        self.assertEqual(results[1].run_id, first.run_id)

    def test_count_by_status(self) -> None:
        with transaction(self.conn):
            self.repo.create(self.conn, self.make_run(status=RunStatus.PENDING))
            self.repo.create(self.conn, self.make_run(status=RunStatus.PENDING))
        counts = self.repo.count_by_status(self.conn)
        self.assertEqual(counts.get("pending"), 2)

    def test_failure_info_round_trips(self) -> None:
        from data_compass.domain.runs import FailureCategory, FailureInfo

        run = self.make_run(status=RunStatus.RUNNING)
        with transaction(self.conn):
            self.repo.create(self.conn, run)
        failure = FailureInfo(
            category=FailureCategory.OPERATIONAL,
            code="E_LOCKED",
            message="file locked",
            occurred_at=utcnow(),
            context={"path": "/tmp/x"},
        )
        failed = run.with_transition(RunStatus.FAILED, at=utcnow(), failure=failure)
        with transaction(self.conn):
            self.repo.update(self.conn, failed)

        fetched = self.repo.get(self.conn, run.run_id)
        self.assertIsNotNone(fetched.failure)
        self.assertEqual(fetched.failure.category, FailureCategory.OPERATIONAL)
        self.assertEqual(fetched.failure.code, "E_LOCKED")
        self.assertEqual(fetched.failure.context, {"path": "/tmp/x"})


if __name__ == "__main__":
    unittest.main()
