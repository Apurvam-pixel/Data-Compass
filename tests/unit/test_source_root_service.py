"""SourceRootService tests: registration, portability, validation, and
the mandatory workspace self-ingestion / overlap protection scenarios:

  1. source root equals workspace root
  2. source root is a parent (ancestor) of the workspace root
  3. source root is safely outside the workspace
  4. workspace is a parent of the source root (nested inside workspace)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.config.paths import WorkspaceLayout
from data_compass.exceptions import ValidationError, WorkspaceError
from data_compass.services.source_root_service import SourceRootService
from data_compass.storage.database import get_connection, apply_migrations


class TestSourceRootServiceBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.workspace_root = self.tmp_path / "DataCompassWorkspace"
        self.workspace_root.mkdir()
        self.db_file = self.workspace_root / "database" / "data_compass.db"
        conn = get_connection(self.db_file)
        apply_migrations(conn)
        conn.close()
        self.svc = SourceRootService(self.db_file, self.workspace_root)


class TestRegistration(TestSourceRootServiceBase):
    def test_register_returns_portable_representation(self) -> None:
        source_dir = self.tmp_path / "CompanySource"
        source_dir.mkdir()
        root = self.svc.register(label="Company Source", root_path=source_dir)
        self.assertTrue(root.source_root_id)
        self.assertEqual(root.label, "Company Source")
        self.assertTrue(root.active)
        # Portable identity is source_root_id + label, not root_path alone;
        # root_path is still recorded as the *current* access path.
        self.assertEqual(Path(root.root_path), source_dir.resolve())

    def test_empty_label_rejected(self) -> None:
        source_dir = self.tmp_path / "Src"
        source_dir.mkdir()
        with self.assertRaises(ValidationError):
            self.svc.register(label="   ", root_path=source_dir)

    def test_nonexistent_path_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.svc.register(label="Ghost", root_path=self.tmp_path / "nope")

    def test_file_path_rejected_not_a_directory(self) -> None:
        file_path = self.tmp_path / "a_file.txt"
        file_path.write_text("not a directory")
        with self.assertRaises(ValidationError):
            self.svc.register(label="NotADir", root_path=file_path)

    def test_duplicate_label_rejected(self) -> None:
        dir_a = self.tmp_path / "A"
        dir_a.mkdir()
        dir_b = self.tmp_path / "B"
        dir_b.mkdir()
        self.svc.register(label="Shared Label", root_path=dir_a)
        with self.assertRaises(ValidationError):
            self.svc.register(label="Shared Label", root_path=dir_b)

    def test_duplicate_active_path_under_new_label_rejected(self) -> None:
        source_dir = self.tmp_path / "Src"
        source_dir.mkdir()
        self.svc.register(label="First Label", root_path=source_dir)
        with self.assertRaises(ValidationError):
            self.svc.register(label="Second Label", root_path=source_dir)


class TestWorkspaceOverlapProtection(TestSourceRootServiceBase):
    def test_scenario_1_source_root_equals_workspace_root(self) -> None:
        with self.assertRaises(WorkspaceError) as ctx:
            self.svc.register(label="Same", root_path=self.workspace_root)
        self.assertEqual(ctx.exception.details["relationship"], "identical to")

    def test_scenario_2_source_root_is_ancestor_of_workspace(self) -> None:
        with self.assertRaises(WorkspaceError) as ctx:
            self.svc.register(label="Parent", root_path=self.tmp_path)
        self.assertEqual(ctx.exception.details["relationship"], "an ancestor of")

    def test_scenario_3_source_root_safely_outside_workspace(self) -> None:
        outside = self.tmp_path / "CompanyDrive"
        outside.mkdir()
        root = self.svc.register(label="Outside", root_path=outside)
        self.assertTrue(root.active)

    def test_scenario_4_workspace_is_ancestor_of_source_root(self) -> None:
        nested = self.workspace_root / "nested_source"
        nested.mkdir()
        with self.assertRaises(WorkspaceError) as ctx:
            self.svc.register(label="Nested", root_path=nested)
        self.assertEqual(ctx.exception.details["relationship"], "nested inside")

    def test_source_archive_subdirectory_specifically_is_rejected(self) -> None:
        layout = WorkspaceLayout.from_root(self.workspace_root)
        layout.ensure()
        with self.assertRaises(WorkspaceError):
            self.svc.register(label="ArchiveItself", root_path=layout.source_archive)


class TestLifecycleOperations(TestSourceRootServiceBase):
    def test_get_and_get_by_label(self) -> None:
        source_dir = self.tmp_path / "Src"
        source_dir.mkdir()
        root = self.svc.register(label="MyLabel", root_path=source_dir)
        self.assertEqual(self.svc.get(root.source_root_id).source_root_id, root.source_root_id)
        self.assertEqual(self.svc.get_by_label("MyLabel").source_root_id, root.source_root_id)

    def test_list_active_only_excludes_deactivated(self) -> None:
        source_dir = self.tmp_path / "Src"
        source_dir.mkdir()
        root = self.svc.register(label="MyLabel", root_path=source_dir)
        self.svc.deactivate(root.source_root_id)
        self.assertEqual(self.svc.list(active_only=True), [])
        self.assertEqual(len(self.svc.list(active_only=False)), 1)

    def test_deactivate_then_reactivate_round_trips(self) -> None:
        source_dir = self.tmp_path / "Src"
        source_dir.mkdir()
        root = self.svc.register(label="MyLabel", root_path=source_dir)
        deactivated = self.svc.deactivate(root.source_root_id)
        self.assertFalse(deactivated.active)
        reactivated = self.svc.reactivate(root.source_root_id)
        self.assertTrue(reactivated.active)


if __name__ == "__main__":
    unittest.main()
