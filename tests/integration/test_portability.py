"""Portability verification.

These tests demonstrate that Data Compass does not depend on any single,
hard-coded, machine-specific path: the same code, run against several
independent temporary "workspace roots" (standing in for different
machines/drives/usernames), initializes correctly every time and produces
an isolated, non-overlapping workspace for each root.

Also covers Prompt 3 portability: source-root registration is portable
(current path is operational, not identity), archive object identity is
content-addressed rather than tied to any machine path, and the exported
source manifest excludes machine-specific absolute paths by default.

This is the automated counterpart to docs/PORTABILITY_AND_RECOVERY.md.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from data_compass.cli.main import main
from data_compass.config import load_config
from data_compass.config.paths import WorkspaceLayout
from data_compass.services.manifest_service import ManifestService
from data_compass.services.profile_export_service import ProfileExportService
from data_compass.services.source_root_service import SourceRootService
from data_compass.services.source_scan_service import SourceScanService
from data_compass.services.workbook_profiling_service import WorkbookProfilingService
from data_compass.storage import apply_migrations, database_status, get_connection
from tests.fixtures.ooxml_builder import SheetSpec, build_workbook_bytes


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


class TestSourceCustodyPortability(unittest.TestCase):
    """Prompt 3: source-root current path is operational, not identity;
    archive identity is content-addressed; the exported manifest excludes
    machine-specific absolute paths by default."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _build_workspace(self, machine_label: str):
        workspace_root = self.tmp_path / machine_label / "DataCompassWorkspace"
        workspace = WorkspaceLayout.from_root(workspace_root)
        workspace.ensure()
        conn = get_connection(workspace.database_file)
        apply_migrations(conn)
        conn.close()
        return workspace_root, workspace

    def test_same_content_registers_identically_under_different_machine_paths(self) -> None:
        """Simulates the same logical source (e.g. a restored backup)
        appearing at a different absolute path on two different
        "machines": the resulting content identity and archive digest
        must be identical, even though the source-root current path and
        workspace root differ completely."""
        content_bytes = b"same underlying marketing data bytes"

        digests = []
        for machine_label in ("machine_a", "machine_b"):
            workspace_root, workspace = self._build_workspace(machine_label)
            source_dir = self.tmp_path / machine_label / "Drive" / "MarketingData"
            source_dir.mkdir(parents=True)
            (source_dir / "customers.xlsx").write_bytes(content_bytes)

            root_svc = SourceRootService(workspace.database_file, workspace_root)
            scan_svc = SourceScanService(workspace.database_file, workspace)
            root = root_svc.register(label="Marketing Data", root_path=source_dir)
            scan_svc.scan(root.source_root_id)

            manifest = ManifestService(workspace.database_file).build_manifest()
            digests.append(manifest["content_objects"][0]["digest"])

        self.assertEqual(digests[0], digests[1])

    def test_exported_manifest_excludes_machine_specific_paths_by_default(self) -> None:
        workspace_root, workspace = self._build_workspace("machine_x")
        source_dir = self.tmp_path / "machine_x" / "SourceData"
        source_dir.mkdir(parents=True)
        (source_dir / "data.csv").write_bytes(b"portable content")

        root_svc = SourceRootService(workspace.database_file, workspace_root)
        scan_svc = SourceScanService(workspace.database_file, workspace)
        root = root_svc.register(label="Source Data", root_path=source_dir)
        scan_svc.scan(root.source_root_id)

        manifest = ManifestService(workspace.database_file).build_manifest()
        serialized = json.dumps(manifest)
        self.assertNotIn(str(workspace_root), serialized)
        self.assertNotIn(str(source_dir), serialized)

        # Archive identity itself must be content-addressed, not derived
        # from any machine-specific path.
        archive_path = manifest["archive_objects"][0]["archive_relative_path"]
        self.assertNotIn(str(workspace_root), archive_path)
        self.assertTrue(archive_path.startswith("sha256/"))



class TestWorkbookProfilingPortability(unittest.TestCase):
    """Prompt 4: structural profiling identity (content_id + profiler
    name/version) and its export must be exactly as portable as Prompt
    3's source custody -- the same workbook bytes profiled on two
    independent "machines" (different workspace roots, different
    absolute archive paths) must yield identical structural facts, and
    the profile export must carry no machine-specific path."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _profile_on_machine(self, machine_label: str, data: bytes):
        workspace_root = self.tmp_path / machine_label / "DataCompassWorkspace"
        workspace = WorkspaceLayout.from_root(workspace_root)
        workspace.ensure()
        conn = get_connection(workspace.database_file)
        apply_migrations(conn)
        conn.close()

        source_dir = self.tmp_path / machine_label / "Drive" / "Reports"
        source_dir.mkdir(parents=True)
        (source_dir / "report.xlsx").write_bytes(data)

        root_svc = SourceRootService(workspace.database_file, workspace_root)
        scan_svc = SourceScanService(workspace.database_file, workspace)
        root = root_svc.register(label="Reports", root_path=source_dir)
        scan_svc.scan(root.source_root_id)

        profiling_svc = WorkbookProfilingService(workspace.database_file, workspace)
        batch = profiling_svc.profile_pending(limit=10)
        self.assertEqual(batch.counters["total"], 1)
        profile_id = batch.workbook_profile_ids[0]
        profile = profiling_svc.get_profile(profile_id)
        return workspace_root, workspace, profiling_svc, profile

    def test_same_workbook_profiles_identically_on_two_machines(self) -> None:
        data = build_workbook_bytes([SheetSpec(name="Data", rows=[])])
        _, _, _, profile_a = self._profile_on_machine("machine_a", data)
        _, _, _, profile_b = self._profile_on_machine("machine_b", data)

        # Identity itself is content-addressed + profiler-identity-based,
        # so the SAME bytes profiled by the SAME profiler version resolve
        # to the SAME workbook_profile_id on both machines.
        self.assertEqual(profile_a.workbook_profile_id, profile_b.workbook_profile_id)
        self.assertEqual(profile_a.content_id, profile_b.content_id)
        self.assertEqual(profile_a.sheet_count, profile_b.sheet_count)
        self.assertEqual(profile_a.detected_format, profile_b.detected_format)
        self.assertEqual(profile_a.status, profile_b.status)

    def test_profile_export_excludes_machine_specific_paths(self) -> None:
        data = build_workbook_bytes([SheetSpec(name="Data", rows=[])])
        workspace_root, workspace, _, profile = self._profile_on_machine("machine_x", data)

        export = ProfileExportService(workspace.database_file).build_export()
        serialized = json.dumps(export)
        self.assertNotIn(str(workspace_root), serialized)
        self.assertNotIn(str(workspace.source_archive), serialized)

        # internal_sheet_ref is a path *inside* the zip container, never a
        # filesystem path on this machine.
        ref = export["worksheet_profiles"][0]["internal_sheet_ref"]
        self.assertNotIn(str(workspace_root), ref)
        self.assertEqual(ref, "xl/worksheets/sheet1.xml")


if __name__ == "__main__":
    unittest.main()
