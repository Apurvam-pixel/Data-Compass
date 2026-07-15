"""Transaction-policy tests: commit on success, rollback on exception."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.runs import ProcessingRun, RunStatus
from data_compass.identifiers import new_id, utcnow
from data_compass.storage import bootstrap_database, get_connection, transaction
from data_compass.storage.runs_repository import RunRepository


class TestTransactionPolicy(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_file = Path(self._tmp.name) / "db" / "data_compass.db"
        self.addCleanup(self._tmp.cleanup)
        bootstrap_database(self.db_file).close()
        self.conn = get_connection(self.db_file)
        self.addCleanup(self.conn.close)
        self.repo = RunRepository()

    def test_successful_multi_step_work_commits(self) -> None:
        run_a = ProcessingRun(
            run_id=new_id(), run_type="a", status=RunStatus.PENDING, created_at=utcnow()
        )
        run_b = ProcessingRun(
            run_id=new_id(), run_type="b", status=RunStatus.PENDING, created_at=utcnow()
        )

        with transaction(self.conn):
            self.repo.create(self.conn, run_a)
            self.repo.create(self.conn, run_b)

        self.assertIsNotNone(self.repo.get(self.conn, run_a.run_id))
        self.assertIsNotNone(self.repo.get(self.conn, run_b.run_id))

    def test_failed_multi_step_work_rolls_back_entirely(self) -> None:
        run_a = ProcessingRun(
            run_id=new_id(), run_type="a", status=RunStatus.PENDING, created_at=utcnow()
        )

        with self.assertRaises(RuntimeError):
            with transaction(self.conn):
                self.repo.create(self.conn, run_a)
                raise RuntimeError("simulated mid-transaction failure")

        # Neither the first insert nor anything after it should be visible:
        # the whole unit of work rolled back together.
        self.assertIsNone(self.repo.get(self.conn, run_a.run_id))

    def test_connection_remains_usable_after_rollback(self) -> None:
        run_a = ProcessingRun(
            run_id=new_id(), run_type="a", status=RunStatus.PENDING, created_at=utcnow()
        )
        try:
            with transaction(self.conn):
                self.repo.create(self.conn, run_a)
                raise RuntimeError("boom")
        except RuntimeError:
            pass

        # The same connection must still work for a subsequent, unrelated
        # transaction -- a rollback must not leave it wedged.
        run_b = ProcessingRun(
            run_id=new_id(), run_type="b", status=RunStatus.PENDING, created_at=utcnow()
        )
        with transaction(self.conn):
            self.repo.create(self.conn, run_b)
        self.assertIsNotNone(self.repo.get(self.conn, run_b.run_id))

    def test_partial_failure_does_not_leave_first_insert_orphaned(self) -> None:
        run_a = ProcessingRun(
            run_id=new_id(), run_type="a", status=RunStatus.PENDING, created_at=utcnow()
        )
        run_b_duplicate_id = ProcessingRun(
            run_id=run_a.run_id, run_type="duplicate", status=RunStatus.PENDING, created_at=utcnow()
        )

        with self.assertRaises(Exception):
            with transaction(self.conn):
                self.repo.create(self.conn, run_a)
                # Second create with the same primary key violates the
                # UNIQUE/PRIMARY KEY constraint -- the whole block must roll
                # back, not just fail on the second statement.
                self.repo.create(self.conn, run_b_duplicate_id)

        self.assertIsNone(self.repo.get(self.conn, run_a.run_id))


if __name__ == "__main__":
    unittest.main()
