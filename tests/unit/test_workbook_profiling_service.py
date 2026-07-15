"""Service-level tests for ``WorkbookProfilingService``: end-to-end
profiling against the archive (never the source root), status mapping
for every format category, idempotent re-profiling, and bounded-batch
processing that never aborts on one bad workbook
(docs/DATA_INVARIANTS.md #2).
"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from data_compass.config.paths import WorkspaceLayout
from data_compass.domain.profile import ProfileStatus
from data_compass.domain.source import (
    ArchiveObject,
    ArchiveStatus,
    FileClassification,
    ObservationOutcome,
    SourceObservation,
    SourceRoot,
)
from data_compass.exceptions import ValidationError
from data_compass.identifiers import new_id, utcnow
from data_compass.services.workbook_profiling_service import (
    PROFILER_NAME,
    PROFILER_VERSION,
    WorkbookProfilingService,
)
from data_compass.storage.archive_repository import ArchiveObjectRepository, compute_archive_id
from data_compass.storage.content_repository import ContentObjectRepository
from data_compass.storage.database import bootstrap_database, get_connection, transaction
from data_compass.storage.source_observation_repository import SourceObservationRepository
from data_compass.storage.source_root_repository import SourceRootRepository
from tests.fixtures.ooxml_builder import (
    SheetSpec,
    build_csv_bytes,
    build_ole_signature_bytes,
    build_truncated_zip_bytes,
    build_workbook_bytes,
)


class WorkbookProfilingServiceTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

        self.workspace = WorkspaceLayout.from_root(self.tmp_path / "workspace")
        self.workspace.ensure()
        self.db_file = self.workspace.database_file
        bootstrap_database(self.db_file).close()

        self.content_repo = ContentObjectRepository()
        self.archive_repo = ArchiveObjectRepository()
        self.obs_repo = SourceObservationRepository()
        self.root_repo = SourceRootRepository()
        self.service = WorkbookProfilingService(self.db_file, self.workspace)

    def _archive_bytes(self, data: bytes, *, extension: str, label: str) -> str:
        """Register a content object, a source observation, and an
        archived copy for `data`, mirroring what SourceScanService would
        do -- returns the content_id."""
        digest = hashlib.sha256(data).hexdigest()
        conn = get_connection(self.db_file)
        try:
            with transaction(conn):
                content, _ = self.content_repo.get_or_create(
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
                    source_root_id=new_id(), label=label,
                    root_path=str(self.tmp_path / label), created_at=utcnow(),
                )
                self.root_repo.create(conn, root)
                obs = SourceObservation(
                    observation_id=new_id(), source_root_id=root.source_root_id,
                    relative_path=f"{label}{extension}", filename=f"{label}{extension}",
                    extension=extension, file_classification=FileClassification.CANDIDATE_DATA,
                    content_id=content.content_id, observed_size_bytes=len(data),
                    observed_mtime=utcnow(), discovery_run_id=run_id, discovered_at=utcnow(),
                    last_confirmed_at=utcnow(), last_confirmed_run_id=run_id,
                    outcome=ObservationOutcome.REGISTERED, is_current=True,
                )
                self.obs_repo.create(conn, obs)
                rel = f"{content.content_id}{extension}"
                (self.workspace.source_archive / rel).write_bytes(data)
                self.archive_repo.create(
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
        return content.content_id


class TestProfileContentEndToEnd(WorkbookProfilingServiceTestBase):
    def test_valid_xlsx_profiles_as_completed(self) -> None:
        data = build_workbook_bytes([SheetSpec(name="Data", rows=[])])
        content_id = self._archive_bytes(data, extension=".xlsx", label="good")
        profile = self.service.profile_content(content_id)
        self.assertEqual(profile.status, ProfileStatus.COMPLETED)
        self.assertEqual(profile.profiler_name, PROFILER_NAME)
        self.assertEqual(profile.profiler_version, PROFILER_VERSION)
        self.assertEqual(profile.sheet_count, 1)

    def test_worksheets_and_warnings_are_persisted_and_linked(self) -> None:
        from tests.fixtures.ooxml_builder import CellSpec, RowSpec

        data = build_workbook_bytes(
            [SheetSpec(name="Data", rows=[RowSpec(1, cells=[CellSpec("A1", value="x")])])]
        )
        content_id = self._archive_bytes(data, extension=".xlsx", label="withdata")
        profile = self.service.profile_content(content_id)
        sheets = self.service.list_worksheets(profile.workbook_profile_id)
        self.assertEqual(len(sheets), 1)
        self.assertEqual(sheets[0].workbook_profile_id, profile.workbook_profile_id)
        self.assertEqual(sheets[0].non_empty_cell_count, 1)

    def test_content_without_archive_raises_validation_error(self) -> None:
        conn = get_connection(self.db_file)
        try:
            with transaction(conn):
                content, _ = self.content_repo.get_or_create(
                    conn, algorithm="sha256", digest="b" * 64, size_bytes=10
                )
        finally:
            conn.close()
        with self.assertRaises(ValidationError):
            self.service.profile_content(content.content_id)


class TestStatusMappingPerFormat(WorkbookProfilingServiceTestBase):
    def test_legacy_xls_is_unsupported(self) -> None:
        content_id = self._archive_bytes(
            build_ole_signature_bytes(filler=b"A"), extension=".xls", label="legacy"
        )
        profile = self.service.profile_content(content_id)
        self.assertEqual(profile.status, ProfileStatus.UNSUPPORTED)

    def test_encrypted_looking_file_is_blocked_encrypted(self) -> None:
        content_id = self._archive_bytes(
            build_ole_signature_bytes(filler=b"B"), extension=".xlsx", label="encrypted"
        )
        profile = self.service.profile_content(content_id)
        self.assertEqual(profile.status, ProfileStatus.BLOCKED_ENCRYPTED)

    def test_csv_is_deferred(self) -> None:
        content_id = self._archive_bytes(build_csv_bytes(), extension=".csv", label="data")
        profile = self.service.profile_content(content_id)
        self.assertEqual(profile.status, ProfileStatus.DEFERRED)

    def test_invalid_zip_is_failed(self) -> None:
        valid = build_workbook_bytes([SheetSpec(name="S", rows=[])])
        content_id = self._archive_bytes(
            build_truncated_zip_bytes(valid), extension=".xlsx", label="broken"
        )
        profile = self.service.profile_content(content_id)
        self.assertEqual(profile.status, ProfileStatus.FAILED)
        warnings = self.service.list_warnings(profile.workbook_profile_id)
        self.assertTrue(len(warnings) >= 1)


class TestIdempotentReprofiling(WorkbookProfilingServiceTestBase):
    def test_reprofiling_same_content_replaces_not_duplicates(self) -> None:
        data = build_workbook_bytes([SheetSpec(name="S", rows=[])])
        content_id = self._archive_bytes(data, extension=".xlsx", label="idempotent")
        first = self.service.profile_content(content_id)
        second = self.service.profile_content(content_id)
        self.assertEqual(first.workbook_profile_id, second.workbook_profile_id)
        all_profiles = self.service.list_profiles()
        self.assertEqual(len(all_profiles), 1)

    def test_get_profile_by_content_id(self) -> None:
        data = build_workbook_bytes([SheetSpec(name="S", rows=[])])
        content_id = self._archive_bytes(data, extension=".xlsx", label="lookup")
        profile = self.service.profile_content(content_id)
        fetched = self.service.get_profile_by_content_id(content_id)
        self.assertEqual(fetched.workbook_profile_id, profile.workbook_profile_id)

    def test_get_profile_by_content_id_returns_none_when_absent(self) -> None:
        self.assertIsNone(self.service.get_profile_by_content_id("nonexistent-content-id"))


class TestBoundedBatchProfiling(WorkbookProfilingServiceTestBase):
    def test_batch_profiles_all_pending_content_heterogeneously(self) -> None:
        good = build_workbook_bytes([SheetSpec(name="S", rows=[])])
        self._archive_bytes(good, extension=".xlsx", label="good")
        self._archive_bytes(
            build_ole_signature_bytes(filler=b"X"), extension=".xls", label="legacy"
        )
        self._archive_bytes(build_csv_bytes(), extension=".csv", label="deferred")

        result = self.service.profile_pending(limit=100)
        self.assertEqual(result.counters["total"], 3)
        self.assertEqual(result.counters[ProfileStatus.COMPLETED.value], 1)
        self.assertEqual(result.counters[ProfileStatus.UNSUPPORTED.value], 1)
        self.assertEqual(result.counters[ProfileStatus.DEFERRED.value], 1)
        self.assertEqual(len(result.workbook_profile_ids), 3)

    def test_batch_is_idempotent_second_run_finds_nothing(self) -> None:
        self._archive_bytes(
            build_workbook_bytes([SheetSpec(name="S", rows=[])]), extension=".xlsx", label="a"
        )
        self.service.profile_pending(limit=100)
        second = self.service.profile_pending(limit=100)
        self.assertEqual(second.counters["total"], 0)

    def test_batch_respects_limit(self) -> None:
        for i in range(5):
            self._archive_bytes(
                build_workbook_bytes([SheetSpec(name=f"S{i}", rows=[])]),
                extension=".xlsx",
                label=f"item{i}",
            )
        result = self.service.profile_pending(limit=2)
        self.assertEqual(result.counters["total"], 2)


if __name__ == "__main__":
    unittest.main()
