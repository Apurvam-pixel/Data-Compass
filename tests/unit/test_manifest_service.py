"""ManifestService tests: portable export excludes machine-specific
absolute paths by default, opt-in inclusion, scoping, and valid JSON
round-tripping."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from data_compass.config.paths import WorkspaceLayout
from data_compass.services.manifest_service import ManifestService
from data_compass.services.source_root_service import SourceRootService
from data_compass.services.source_scan_service import SourceScanService
from data_compass.storage.database import apply_migrations, get_connection


class TestManifestService(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

        self.workspace_root = self.tmp_path / "DataCompassWorkspace"
        self.workspace = WorkspaceLayout.from_root(self.workspace_root)
        self.workspace.ensure()
        conn = get_connection(self.workspace.database_file)
        apply_migrations(conn)
        conn.close()

        self.root_svc = SourceRootService(self.workspace.database_file, self.workspace_root)
        self.scan_svc = SourceScanService(self.workspace.database_file, self.workspace)
        self.manifest_svc = ManifestService(self.workspace.database_file)

        self.source_dir = self.tmp_path / "CompanySource"
        self.source_dir.mkdir()
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        self.root = self.root_svc.register(label="Company Source", root_path=self.source_dir)
        self.scan_svc.scan(self.root.source_root_id)

    def test_default_manifest_excludes_machine_paths(self) -> None:
        manifest = self.manifest_svc.build_manifest()
        self.assertFalse(manifest["includes_machine_paths"])
        self.assertNotIn("root_path", manifest["source_roots"][0])

    def test_default_manifest_contains_no_absolute_machine_paths_anywhere(self) -> None:
        manifest = self.manifest_svc.build_manifest()
        serialized = json.dumps(manifest)
        self.assertNotIn(str(self.workspace_root), serialized)
        self.assertNotIn(str(self.source_dir), serialized)

    def test_include_machine_paths_opt_in(self) -> None:
        manifest = self.manifest_svc.build_manifest(include_machine_paths=True)
        self.assertTrue(manifest["includes_machine_paths"])
        self.assertIn("root_path", manifest["source_roots"][0])
        self.assertEqual(manifest["source_roots"][0]["root_path"], str(self.source_dir.resolve()))

    def test_manifest_is_json_serializable(self) -> None:
        manifest = self.manifest_svc.build_manifest()
        json.dumps(manifest)  # must not raise

    def test_manifest_contains_expected_sections(self) -> None:
        manifest = self.manifest_svc.build_manifest()
        self.assertEqual(len(manifest["source_roots"]), 1)
        self.assertEqual(len(manifest["content_objects"]), 1)
        self.assertEqual(len(manifest["source_observations"]), 1)
        self.assertEqual(len(manifest["archive_objects"]), 1)

    def test_scoped_manifest_filters_to_one_source_root(self) -> None:
        other_dir = self.tmp_path / "OtherSource"
        other_dir.mkdir()
        (other_dir / "Other.csv").write_bytes(b"other-bytes")
        other_root = self.root_svc.register(label="Other Source", root_path=other_dir)
        self.scan_svc.scan(other_root.source_root_id)

        scoped = self.manifest_svc.build_manifest(source_root_id=self.root.source_root_id)
        self.assertEqual(len(scoped["source_roots"]), 1)
        self.assertEqual(scoped["source_roots"][0]["source_root_id"], self.root.source_root_id)
        self.assertEqual(len(scoped["source_observations"]), 1)

    def test_export_to_file_writes_valid_json(self) -> None:
        destination = self.tmp_path / "out" / "manifest.json"
        result_path = self.manifest_svc.export_to_file(destination)
        self.assertEqual(result_path, destination)
        self.assertTrue(destination.exists())
        reloaded = json.loads(destination.read_text())
        self.assertEqual(reloaded["manifest_version"], 1)

    def test_current_observations_only_by_default(self) -> None:
        path = self.source_dir / "Customers.xlsx"
        path.write_bytes(b"changed-bytes-now")
        self.scan_svc.scan(self.root.source_root_id)

        manifest = self.manifest_svc.build_manifest()
        self.assertEqual(len(manifest["source_observations"]), 1)
        self.assertFalse(manifest["includes_historical_observations"])

        manifest_with_history = self.manifest_svc.build_manifest(current_observations_only=False)
        self.assertEqual(len(manifest_with_history["source_observations"]), 2)
        self.assertTrue(manifest_with_history["includes_historical_observations"])


if __name__ == "__main__":
    unittest.main()
