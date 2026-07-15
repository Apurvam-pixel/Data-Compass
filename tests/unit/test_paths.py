"""WorkspaceLayout resolution and directory-creation tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.config.paths import WorkspaceLayout


class TestWorkspaceLayout(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_from_root_computes_all_subdirectories(self) -> None:
        layout = WorkspaceLayout.from_root(self.tmp_path)
        self.assertEqual(layout.root, self.tmp_path.resolve())
        self.assertEqual(layout.source_archive, self.tmp_path.resolve() / "source_archive")
        self.assertEqual(layout.database, self.tmp_path.resolve() / "database")
        self.assertEqual(
            layout.database_file, self.tmp_path.resolve() / "database" / "data_compass.db"
        )

    def test_ensure_creates_directories_idempotently(self) -> None:
        layout = WorkspaceLayout.from_root(self.tmp_path / "ws")
        layout.ensure()
        for directory in layout.all_directories():
            self.assertTrue(directory.exists())
            self.assertTrue(directory.is_dir())

        marker = layout.exports / "marker.txt"
        marker.write_text("preserve me", encoding="utf-8")
        layout.ensure()
        self.assertTrue(marker.exists())
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve me")

    def test_layout_is_reproducible_from_same_root(self) -> None:
        root = self.tmp_path / "ws"
        layout_a = WorkspaceLayout.from_root(root)
        layout_b = WorkspaceLayout.from_root(root)
        self.assertEqual(layout_a, layout_b)


if __name__ == "__main__":
    unittest.main()
