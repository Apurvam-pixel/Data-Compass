"""Portability verification.

These tests demonstrate that Data Compass does not depend on any single,
hard-coded, machine-specific path: the same code, run against several
independent temporary "workspace roots" (standing in for different
machines/drives/usernames), initializes correctly every time and produces
an isolated, non-overlapping workspace for each root.

This is the automated counterpart to docs/PORTABILITY_AND_RECOVERY.md.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from data_compass.cli.main import main
from data_compass.config import load_config
from data_compass.storage import database_status


class TestPortability(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_application_initializes_against_multiple_independent_roots(self) -> None:
        roots = [
            self.tmp_path / f"machine_{i}" / "Users" / f"person-{i}" / "DataCompassWorkspace"
            for i in range(3)
        ]

        for root in roots:
            with contextlib.redirect_stdout(io.StringIO()):
                exit_code = main(["--workspace-root", str(root), "init"])
            self.assertEqual(exit_code, 0)
            self.assertTrue(root.exists())
            self.assertTrue((root / "database" / "data_compass.db").exists())

        for root in roots:
            status = database_status(root / "database" / "data_compass.db")
            self.assertTrue(status["exists"])
            for other_root in roots:
                if other_root != root:
                    self.assertNotIn(str(other_root), status["path"])

    def test_config_resolution_has_no_embedded_machine_specific_path(self) -> None:
        root_a = self.tmp_path / "root_a"
        root_b = self.tmp_path / "root_b"

        none_file = self.tmp_path / "none.json"
        config_a = load_config(workspace_root=root_a, env={}, config_file=none_file)
        config_b = load_config(workspace_root=root_b, env={}, config_file=none_file)

        self.assertNotEqual(config_a.workspace_root, config_b.workspace_root)
        self.assertEqual(config_a.workspace_root, root_a.resolve())
        self.assertEqual(config_b.workspace_root, root_b.resolve())

    def test_moving_workspace_root_env_var_changes_resolved_workspace(self) -> None:
        old_location = self.tmp_path / "old_machine" / "workspace"
        new_location = self.tmp_path / "new_machine" / "workspace"

        config_old = load_config(
            env={"DATA_COMPASS_WORKSPACE_ROOT": str(old_location)},
            config_file=self.tmp_path / "none.json",
        )
        config_new = load_config(
            env={"DATA_COMPASS_WORKSPACE_ROOT": str(new_location)},
            config_file=self.tmp_path / "none.json",
        )

        self.assertEqual(config_old.workspace_root, old_location.resolve())
        self.assertEqual(config_new.workspace_root, new_location.resolve())
        self.assertNotEqual(config_old.workspace_root, config_new.workspace_root)


if __name__ == "__main__":
    unittest.main()
