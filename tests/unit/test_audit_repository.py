"""AuditEventRepository storage-boundary tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.audit import new_audit_event
from data_compass.domain.runs import ProcessingRun, RunStatus
from data_compass.identifiers import new_id, utcnow
from data_compass.storage import bootstrap_database, get_connection, transaction
from data_compass.storage.audit_repository import AuditEventRepository
from data_compass.storage.runs_repository import RunRepository


class TestAuditEventRepository(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_file = Path(self._tmp.name) / "db" / "data_compass.db"
        self.addCleanup(self._tmp.cleanup)
        bootstrap_database(self.db_file).close()
        self.conn = get_connection(self.db_file)
        self.addCleanup(self.conn.close)
        self.events = AuditEventRepository()
        self.runs = RunRepository()

    def test_append_and_list_for_run(self) -> None:
        run = ProcessingRun(
            run_id=new_id(), run_type="demo", status=RunStatus.PENDING, created_at=utcnow()
        )
        with transaction(self.conn):
            self.runs.create(self.conn, run)
            self.events.append(self.conn, new_audit_event("run_created", run_id=run.run_id))
            self.events.append(self.conn, new_audit_event("run_started", run_id=run.run_id))

        history = self.events.list_for_run(self.conn, run.run_id)
        self.assertEqual([e.event_type for e in history], ["run_created", "run_started"])

    def test_list_for_run_is_oldest_first(self) -> None:
        import time

        run = ProcessingRun(
            run_id=new_id(), run_type="demo", status=RunStatus.PENDING, created_at=utcnow()
        )
        with transaction(self.conn):
            self.runs.create(self.conn, run)
            self.events.append(self.conn, new_audit_event("first", run_id=run.run_id))
        time.sleep(0.01)
        with transaction(self.conn):
            self.events.append(self.conn, new_audit_event("second", run_id=run.run_id))

        history = self.events.list_for_run(self.conn, run.run_id)
        self.assertEqual([e.event_type for e in history], ["first", "second"])

    def test_list_recent_is_newest_first_and_system_wide(self) -> None:
        import time

        with transaction(self.conn):
            self.events.append(self.conn, new_audit_event("configuration_initialized"))
        time.sleep(0.01)
        with transaction(self.conn):
            self.events.append(self.conn, new_audit_event("workspace_bootstrapped"))

        recent = self.events.list_recent(self.conn)
        self.assertEqual(recent[0].event_type, "workspace_bootstrapped")
        self.assertEqual(recent[1].event_type, "configuration_initialized")

    def test_payload_round_trips(self) -> None:
        with transaction(self.conn):
            self.events.append(
                self.conn, new_audit_event("run_failed", payload={"code": "E_BOOM", "n": 3})
            )
        recent = self.events.list_recent(self.conn)
        self.assertEqual(recent[0].payload, {"code": "E_BOOM", "n": 3})

    def test_repository_exposes_no_mutation_methods(self) -> None:
        # Append-only is enforced at the API surface: there must be no
        # update/delete method exposed on the repository at all.
        public_methods = {
            name for name in dir(AuditEventRepository) if not name.startswith("_")
        }
        self.assertEqual(public_methods, {"append", "list_for_run", "list_recent"})


if __name__ == "__main__":
    unittest.main()
