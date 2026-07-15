"""CLI bootstrap tests: init / status / version commands."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from data_compass.cli.main import main


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _run(self, args: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exit_code = main(args)
        return exit_code, buf.getvalue()

    def test_version_command(self) -> None:
        exit_code, out = self._run(["version"])
        self.assertEqual(exit_code, 0)
        self.assertIn("Data Compass", out)

    def test_init_command_creates_workspace(self) -> None:
        workspace_root = self.tmp_path / "ws"
        exit_code, out = self._run(["--workspace-root", str(workspace_root), "init"])
        self.assertEqual(exit_code, 0)
        self.assertTrue(workspace_root.exists())
        self.assertTrue((workspace_root / "database" / "data_compass.db").exists())
        self.assertTrue((workspace_root / "logs").exists())
        self.assertIn("initialized", out.lower())

    def test_status_command_reports_json(self) -> None:
        workspace_root = self.tmp_path / "ws"
        self._run(["--workspace-root", str(workspace_root), "init"])

        exit_code, out = self._run(["--workspace-root", str(workspace_root), "status"])
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertEqual(report["config"]["workspace_root"], str(workspace_root.resolve()))
        self.assertTrue(report["database"]["exists"])

    def test_status_command_before_init_reports_missing_database(self) -> None:
        workspace_root = self.tmp_path / "not-yet-initialized"
        exit_code, out = self._run(["--workspace-root", str(workspace_root), "status"])
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertFalse(report["database"]["exists"])


if __name__ == "__main__":
    unittest.main()
