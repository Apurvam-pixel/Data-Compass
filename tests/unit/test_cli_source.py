"""CLI tests for Prompt 3 additions: `source-root`, `scan`, `registry`,
`archive`, and `manifest` subcommands, including JSON output and
workspace-overlap protection surfaced through the CLI."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from data_compass.cli.main import main


class TestCliSourceCommandsBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.workspace_root = self.tmp_path / "ws"
        self._run(["init"])

        self.source_dir = self.tmp_path / "CompanySource"
        self.source_dir.mkdir()

    def _run(self, args: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exit_code = main(["--workspace-root", str(self.workspace_root), *args])
        return exit_code, buf.getvalue()

    def _register(self, label: str = "Company Source", path: Path | None = None) -> dict:
        exit_code, out = self._run(
            ["source-root", "register", "--label", label, "--path", str(path or self.source_dir)]
        )
        self.assertEqual(exit_code, 0, out)
        return json.loads(out)


class TestSourceRootCommands(TestCliSourceCommandsBase):
    def test_register_and_list(self) -> None:
        registered = self._register()
        self.assertTrue(registered["active"])
        exit_code, out = self._run(["source-root", "list"])
        self.assertEqual(exit_code, 0)
        roots = json.loads(out)
        self.assertEqual(len(roots), 1)
        self.assertEqual(roots[0]["source_root_id"], registered["source_root_id"])

    def test_show(self) -> None:
        registered = self._register()
        exit_code, out = self._run(["source-root", "show", registered["source_root_id"]])
        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(out)["label"], "Company Source")

    def test_deactivate_and_reactivate(self) -> None:
        registered = self._register()
        exit_code, out = self._run(
            ["source-root", "deactivate", registered["source_root_id"]]
        )
        self.assertEqual(exit_code, 0)
        self.assertFalse(json.loads(out)["active"])

        exit_code, out = self._run(
            ["source-root", "reactivate", registered["source_root_id"]]
        )
        self.assertEqual(exit_code, 0)
        self.assertTrue(json.loads(out)["active"])

    def test_register_rejects_workspace_root_itself(self) -> None:
        exit_code, out = self._run(
            ["source-root", "register", "--label", "Bad", "--path", str(self.workspace_root)]
        )
        self.assertEqual(exit_code, 1)

    def test_register_rejects_nonexistent_path(self) -> None:
        exit_code, out = self._run(
            [
                "source-root",
                "register",
                "--label",
                "Ghost",
                "--path",
                str(self.tmp_path / "nope"),
            ]
        )
        self.assertEqual(exit_code, 1)


class TestScanAndRegistryCommands(TestCliSourceCommandsBase):
    def setUp(self) -> None:
        super().setUp()
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        (self.source_dir / "Notes.txt").write_bytes(b"plain notes")
        self.registered = self._register()

    def test_scan_returns_run_summary(self) -> None:
        exit_code, out = self._run(["scan", "--source-root", self.registered["source_root_id"]])
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["counters"]["registered"], 2)

    def test_scan_no_archive_flag(self) -> None:
        exit_code, out = self._run(
            ["scan", "--source-root", self.registered["source_root_id"], "--no-archive"]
        )
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertEqual(report["counters"]["archived_new"], 0)

    def test_registry_list_shows_current_observations(self) -> None:
        self._run(["scan", "--source-root", self.registered["source_root_id"]])
        exit_code, out = self._run(
            ["registry", "list", "--source-root", self.registered["source_root_id"]]
        )
        self.assertEqual(exit_code, 0)
        observations = json.loads(out)
        self.assertEqual(len(observations), 2)

    def test_registry_show_single_observation(self) -> None:
        self._run(["scan", "--source-root", self.registered["source_root_id"]])
        _, out = self._run(
            ["registry", "list", "--source-root", self.registered["source_root_id"]]
        )
        observation_id = json.loads(out)[0]["observation_id"]
        exit_code, out = self._run(["registry", "show", observation_id])
        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(out)["observation_id"], observation_id)

    def test_registry_duplicates_reports_shared_content(self) -> None:
        (self.source_dir / "duplicate_copy.xlsx").write_bytes(b"xlsx-bytes")
        self._run(["scan", "--source-root", self.registered["source_root_id"]])
        exit_code, out = self._run(["registry", "duplicates"])
        self.assertEqual(exit_code, 0)
        duplicates = json.loads(out)
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0]["observation_count"], 2)

    def test_archive_list_and_verify(self) -> None:
        self._run(["scan", "--source-root", self.registered["source_root_id"]])
        exit_code, out = self._run(["archive", "list"])
        self.assertEqual(exit_code, 0)
        archives = json.loads(out)
        self.assertEqual(len(archives), 2)

        content_id = archives[0]["content_id"]
        exit_code, out = self._run(["archive", "verify", "--content-id", content_id])
        self.assertEqual(exit_code, 0)
        report = json.loads(out)
        self.assertTrue(report["verified"])
        self.assertEqual(report["status"], "verified")

    def test_manifest_export_writes_portable_json(self) -> None:
        self._run(["scan", "--source-root", self.registered["source_root_id"]])
        output_path = self.tmp_path / "manifest.json"
        exit_code, out = self._run(["manifest", "export", "--output", str(output_path)])
        self.assertEqual(exit_code, 0)
        self.assertTrue(output_path.exists())
        manifest = json.loads(output_path.read_text())
        self.assertFalse(manifest["includes_machine_paths"])
        self.assertEqual(len(manifest["source_roots"]), 1)


if __name__ == "__main__":
    unittest.main()
