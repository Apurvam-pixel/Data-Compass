"""Tests for ``ProfileExportService``: portable JSON export of the
structural-profiling registry -- no machine-specific paths, status
filtering, and correct scoping of worksheets/warnings to their workbook
profile.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from data_compass.config.paths import WorkspaceLayout
from data_compass.domain.source import (
    ArchiveObject,
    ArchiveStatus,
    FileClassification,
    ObservationOutcome,
    SourceObservation,
    SourceRoot,
)
from data_compass.identifiers import new_id, utcnow
from data_compass.services.profile_export_service import (
    PROFILE_EXPORT_VERSION,
    ProfileExportService,
)
from data_compass.services.workbook_profiling_service import WorkbookProfilingService
from data_compass.storage.archive_repository import ArchiveObjectRepository, compute_archive_id
from data_compass.storage.content_repository import ContentObjectRepository
from data_compass.storage.database import bootstrap_database, get_connection, transaction
from data_compass.storage.source_observation_repository import SourceObservationRepository
from data_compass.storage.source_root_repository import SourceRootRepository
from tests.fixtures.ooxml_builder import CellSpec, RowSpec, SheetSpec, build_workbook_bytes


class TestProfileExportService(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

        self.workspace = WorkspaceLayout.from_root(self.tmp_path / "workspace")
        self.workspace.ensure()
        self.db_file = self.workspace.database_file
        bootstrap_database(self.db_file).close()

        data = build_workbook_bytes(
            [SheetSpec(name="S", rows=[RowSpec(1, cells=[CellSpec("A1", value="x")])])]
        )
        digest = hashlib.sha256(data).hexdigest()

        content_repo = ContentObjectRepository()
        archive_repo = ArchiveObjectRepository()
        obs_repo = SourceObservationRepository()
        root_repo = SourceRootRepository()

        conn = get_connection(self.db_file)
        try:
            with transaction(conn):
                content, _ = content_repo.get_or_create(
                    conn, algorithm="sha256", digest=digest, size_bytes=len(data)
                )
                run_id = new_id()
                conn.execute(
                    "INSERT INTO processing_runs "
                    "(run_id, run_type, status, context_json, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?);",
                    (run_id, "source_scan", "completed", "{}",
                     utcnow().isoformat(), utcnow().isoformat()),
                )
                root = SourceRoot(
                    source_root_id=new_id(), label="r",
                    root_path=str(self.tmp_path / "sources"), created_at=utcnow(),
                )
                root_repo.create(conn, root)
                obs = SourceObservation(
                    observation_id=new_id(), source_root_id=root.source_root_id,
                    relative_path="a.xlsx", filename="a.xlsx", extension=".xlsx",
                    file_classification=FileClassification.CANDIDATE_DATA,
                    content_id=content.content_id, observed_size_bytes=len(data),
                    observed_mtime=utcnow(), discovery_run_id=run_id, discovered_at=utcnow(),
                    last_confirmed_at=utcnow(), last_confirmed_run_id=run_id,
                    outcome=ObservationOutcome.REGISTERED, is_current=True,
                )
                obs_repo.create(conn, obs)
                rel = f"{content.content_id}.xlsx"
                (self.workspace.source_archive / rel).write_bytes(data)
                archive_repo.create(
                    conn,
                    ArchiveObject(
                        archive_id=compute_archive_id(content.content_id),
                        content_id=content.content_id, archive_relative_path=rel,
                        algorithm="sha256", digest=digest, size_bytes=len(data),
                        status=ArchiveStatus.VERIFIED, archived_at=utcnow(),
                    ),
                )
        finally:
            conn.close()

        self.content_id = content.content_id
        profiling_service = WorkbookProfilingService(self.db_file, self.workspace)
        self.profile = profiling_service.profile_content(content.content_id)
        self.export_service = ProfileExportService(self.db_file)

    def test_export_contains_expected_top_level_shape(self) -> None:
        export = self.export_service.build_export()
        self.assertEqual(export["profile_export_version"], PROFILE_EXPORT_VERSION)
        self.assertIn("generated_at", export)
        self.assertEqual(len(export["workbook_profiles"]), 1)
        self.assertEqual(len(export["worksheet_profiles"]), 1)
        self.assertEqual(
            export["workbook_profiles"][0]["workbook_profile_id"], self.profile.workbook_profile_id
        )

    def test_export_to_file_writes_valid_json_with_no_machine_paths(self) -> None:
        destination = self.tmp_path / "export.json"
        self.export_service.export_to_file(destination)
        loaded = json.loads(destination.read_text())
        dump = json.dumps(loaded)
        self.assertNotIn(str(self.tmp_path), dump)
        self.assertNotIn(str(self.workspace.source_archive), dump)
        self.assertNotIn(str(self.workspace.root), dump)

    def test_status_filter_excludes_non_matching(self) -> None:
        export = self.export_service.build_export(status="failed")
        self.assertEqual(export["workbook_profiles"], [])
        self.assertEqual(export["worksheet_profiles"], [])

    def test_status_filter_includes_matching(self) -> None:
        export = self.export_service.build_export(status="completed")
        self.assertEqual(len(export["workbook_profiles"]), 1)

    def test_internal_sheet_ref_is_a_zip_internal_path_not_a_filesystem_path(self) -> None:
        export = self.export_service.build_export()
        ref = export["worksheet_profiles"][0]["internal_sheet_ref"]
        self.assertEqual(ref, "xl/worksheets/sheet1.xml")
        self.assertFalse(Path(ref).is_absolute())


if __name__ == "__main__":
    uni