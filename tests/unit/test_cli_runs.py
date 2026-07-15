"""CLI tests for Prompt 2 additions: `run` subcommands, `db health`, and
the run-summary/schema-version fields added to `status`."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from data_compass.cli.main import main


class TestCliRunCommands(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.workspace_root = self.tmp_path / "ws"
        self._run(["--workspace-root", str(self.workspace_root), "init"])

    def _run(self, args: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exit_code = main(["--workspace-root", str(self.workspace_root), *args])
        return exit_code, buf.getvalue()

    def _create_run(self, run_type: str = "demo_op") -> dict:
        exit_code, out = self._run(["run", "create", "--type", run_type])
        self.assertEqual(exit_code, 0)
        return json.loads(out)

    def test_db_health_reports_ready(self) -> None:
        exit_code, out = self._run(["db", "health"])
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertTrue(report["ready"])
        self.assertTrue(report["up_to_date"])

    def test_run_create_returns_pending_run(self) -> None:
        report = self._create_run()
        self.assertEqual(report["status"], "pending")
        self.assertIn("run_id", report)

    def test_run_create_rejects_invalid_context_json(self) -> None:
        exit_code, out = self._run(["run", "create", "--type", "x", "--context", "not json"])
        self.assertEqual(exit_code, 1)

    def test_run_start_and_complete(self) -> None:
        created = self._create_run()
        run_id = created["run_id"]

        exit_code, out = self._run(["run", "start", run_id])
        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(out)["status"], "running")

        exit_code, out = self._run(["run", "complete", run_id, "--summary", '{"rows": 5}'])
        self.assertEqual(exit_code, 0)
        completed = json.loads(out)
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["summary"], {"rows": 5})

    def test_run_complete_with_warnings_flag(self) -> None:
        created = self._create_run()
        run_id = created["run_id"]
        self._run(["run", "start", run_id])
        exit_code, out = self._run(["run", "complete", run_id, "--warnings"])
        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(out)["status"], "completed_with_warnings")

    def test_run_fail(self) -> None:
        created = self._create_run()
        run_id = created["run_id"]
        self._run(["run", "start", run_id])
        exit_code, out = self._run(
            [
                "run",
                "fail",
                run_id,
                "--category",
                "validation",
                "--code",
                "E_BAD",
                "--message",
                "bad data",
            ]
        )
        self.assertEqual(exit_code, 0)
        failed = json.loads(out)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["failure"]["code"], "E_BAD")

    def test_run_cancel(self) -> None:
        created = self._create_run()
        exit_code, out = self._run(["run", "cancel", created["run_id"]])
        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(out)["status"], "cancelled")

    def test_invalid_transition_via_cli_returns_error_exit_code(self) -> None:
        created = self._create_run()
        # pending -> completed directly is invalid.
        exit_code, out = self._run(["run", "complete", created["run_id"]])
        self.assertEqual(exit_code, 1)

    def test_run_list(self) -> None:
        self._create_run("alpha")
        self._create_run("beta")
        exit_code, out = self._run(["run", "list"])
        self.assertEqual(exit_code, 0)
        runs = json.loads(out)
        self.assertEqual(len(runs), 2)

    def test_run_list_filters_by_status(self) -> None:
        r1 = self._create_run("alpha")
        self._create_run("beta")
        self._run(["run", "start", r1["run_id"]])
        exit_code, out = self._run(["run", "list", "--status", "running"])
        self.assertEqual(exit_code, 0)
        runs = json.loads(out)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["run_id"], r1["run_id"])

    def test_run_show_includes_audit_history(self) -> None:
        created = self._create_run()
        run_id = created["run_id"]
        self._run(["run", "start", run_id])
        exit_code, out = self._run(["run", "show", run_id])
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertEqual(report["run"]["run_id"], run_id)
        event_types = [e["event_type"] for e in report["audit_history"]]
        self.assertEqual(event_types, ["run_created", "run_started"])

    def test_status_includes_run_summary_and_schema_version(self) -> None:
        self._create_run()
        exit_code, out = self._run(["status"])
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertEqual(report["run_summary"], {"pending": 1})
        self.assertIn("0002_processing_runs", report["database"]["applied_migrations"])


if __name__ == "__main__":
    unittest.main()
