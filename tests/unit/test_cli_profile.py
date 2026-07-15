"""CLI tests for Prompt 4 additions: `profile content`, `profile
pending`, `profile list`, `profile show`, `profile worksheets`, `profile
warnings`, and `profile export` -- exercised end-to-end through
`init` -> `source-root register` -> `scan` -> `profile *`, invoking
``data_compass.cli.main.main`` directly (never a subprocess), matching
the existing CLI test convention (see ``test_cli_source.py``).
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from data_compass.cli.main import main
from tests.fixtures.ooxml_builder import CellSpec, RowSpec, SheetSpec, build_workbook_bytes


class TestCliProfileCommandsBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.workspace_root = self.tmp_path / "ws"
        self._run(["init"])

        self.source_dir = self.tmp_path / "CompanySource"
        self.source_dir.mkdir()

        data = build_workbook_bytes(
            [SheetSpec(name="Data", rows=[RowSpec(1, cells=[CellSpec("A1", value="x")])])]
        )
        (self.source_dir / "report.xlsx").write_bytes(data)

        registered = self._register_and_scan()
        self.content_id = self._first_content_id()

    def _run(self, args: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exit_code = main(["--workspace-root", str(self.workspace_root), *args])
        return exit_code, buf.getvalue()

    def _register_and_scan(self) -> dict:
        exit_code, out = self._run(
            [
                "source-root",
                "register",
                "--label",
                "Company Source",
                "--path",
                str(self.source_dir),
            ]
        )
        self.assertEqual(exit_code, 0, out)
        root = json.loads(out)
        exit_code, out = self._run(["scan", "--source-root", root["source_root_id"]])
        self.assertEqual(exit_code, 0, out)
        return root

    def _first_content_id(self) -> str:
        exit_code, out = self._run(["archive", "list"])
        self.assertEqual(exit_code, 0, out)
        archives = json.loads(out)
        self.assertEqual(len(archives), 1)
        return archives[0]["content_id"]


class TestProfileContentAndPending(TestCliProfileCommandsBase):
    def test_profile_content_produces_completed_profile(self) -> None:
        exit_code, out = self._run(["profile", "content", "--content-id", self.content_id])
        self.assertEqual(exit_code, 0, out)
        profile = json.loads(out)
        self.assertEqual(profile["status"], "completed")
        self.assertEqual(profile["detected_format"], "ooxml_xlsx")
        self.assertEqual(profile["sheet_count"], 1)

    def test_profile_pending_discovers_and_profiles(self) -> None:
        exit_code, out = self._run(["profile", "pending", "--limit", "10"])
        self.assertEqual(exit_code, 0, out)
        result = json.loads(out)
        self.assertEqual(result["counters"]["total"], 1)
        self.assertEqual(len(result["workbook_profile_ids"]), 1)

    def test_profile_pending_is_idempotent(self) -> None:
        self._run(["profile", "pending", "--limit", "10"])
        exit_code, out = self._run(["profile", "pending", "--limit", "10"])
        self.assertEqual(exit_code, 0, out)
        result = json.loads(out)
        self.assertEqual(result["counters"]["total"], 0)


class TestProfileListShowWorksheetsWarnings(TestCliProfileCommandsBase):
    def setUp(self) -> None:
        super().setUp()
        exit_code, out = self._run(["profile", "content", "--content-id", self.content_id])
        self.assertEqual(exit_code, 0, out)
        self.profile = json.loads(out)

    def test_profile_list_shows_the_profile(self) -> None:
        exit_code, out = self._run(["profile", "list"])
        self.assertEqual(exit_code, 0, out)
        profiles = json.loads(out)
        self.assertEqual(len(profiles), 1)
        self.assertEqual(profiles[0]["workbook_profile_id"], self.profile["workbook_profile_id"])

    def test_profile_list_status_filter(self) -> None:
        exit_code, out = self._run(["profile", "list", "--status", "failed"])
        self.assertEqual(exit_code, 0, out)
        self.assertEqual(json.loads(out), [])

        exit_code, out = self._run(["profile", "list", "--status", "completed"])
        self.assertEqual(exit_code, 0, out)
        self.assertEqual(len(json.loads(out)), 1)

    def test_profile_show_includes_worksheets_and_warnings(self) -> None:
        exit_code, out = self._run(["profile", "show", self.profile["workbook_profile_id"]])
        self.assertEqual(exit_code, 0, out)
        report = json.loads(out)
        self.assertEqual(
            report["workbook_profile"]["workbook_profile_id"],
            self.profile["workbook_profile_id"],
        )
        self.assertEqual(len(report["worksheets"]), 1)
        self.assertEqual(report["worksheets"][0]["sheet_name"], "Data")
        self.assertEqual(report["warnings"], [])

    def test_profile_worksheets_command(self) -> None:
        exit_code, out = self._run(["profile", "worksheets", self.profile["workbook_profile_id"]])
        self.assertEqual(exit_code, 0, out)
        sheets = json.loads(out)
        self.assertEqual(len(sheets), 1)
        self.assertEqual(sheets[0]["non_empty_cell_count"], 1)

    def test_profile_warnings_command_empty_for_clean_workbook(self) -> None:
        exit_code, out = self._run(["profile", "warnings", self.profile["workbook_profile_id"]])
        self.assertEqual(exit_code, 0, out)
        self.assertEqual(json.loads(out), [])

    def test_profile_show_unknown_id_errors_cleanly(self) -> None:
        exit_code, out = self._run(["profile", "show", "does-not-exist"])
        self.assertEqual(exit_code, 1)


class TestProfileExportCommand(TestCliProfileCommandsBase):
    def test_export_writes_portable_json_file(self) -> None:
        self._run(["profile", "content", "--content-id", self.content_id])
        destination = self.tmp_path / "export.json"
        exit_code, out = self._run(["profile", "export", "--output", str(destination)])
        self.assertEqual(exit_code, 0, out)
        self.assertTrue(destination.exists())
        loaded = json.loads(destination.read_text())
        self.assertEqual(len(loaded["workbook_profiles"]), 1)
        dump = json.dumps(loaded)
        self.assertNotIn(str(self.tmp_path), dump)


if __name__ == "__main__":
    unittest.main()
