"""Repository-layer tests for structural profiling
(``data_compass.storage.workbook_profile_repository`` /
``worksheet_profile_repository`` / ``profile_warning_repository``):
identity/idempotency (deterministic IDs, upsert-replace semantics), the
replace-on-re-profile strategy for child rows, and basic CRUD/list
behavior.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.profile import (
    DetectedFormat,
    ProfileStatus,
    ProfileWarning,
    SheetVisibility,
    WorkbookProfile,
    WorksheetProfile,
)
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import new_id, utcnow
from data_compass.storage.content_repository import ContentObjectRepository
from data_compass.storage.database import bootstrap_database, transaction
from data_compass.storage.profile_warning_repository import ProfileWarningRepository
from data_compass.storage.worksheet_profile_repository import (
    WorksheetProfileRepository,
    compute_worksheet_profile_id,
)
from data_compass.storage.workbook_profile_repository import (
    WorkbookProfileRepository,
    compute_workbook_profile_id,
)


class ProfileRepositoryTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        db_file = self.tmp_path / "db" / "data_compass.db"

        self.conn = bootstrap_database(db_file)
        self.addCleanup(self.conn.close)

        self.content_repo = ContentObjectRepository()
        self.wb_repo = WorkbookProfileRepository()
        self.ws_repo = WorksheetProfileRepository()
        self.warn_repo = ProfileWarningRepository()

        with transaction(self.conn):
            self.content, _ = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="a" * 64, size_bytes=1000
            )
            self.run_id = new_id()
            self.conn.execute(
                "INSERT INTO processing_runs "
                "(run_id, run_type, status, context_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?);",
                (self.run_id, "workbook_profiling", "completed", "{}",
                 utcnow().isoformat(), utcnow().isoformat()),
            )

    def _make_profile(self, **overrides) -> WorkbookProfile:
        defaults = dict(
            workbook_profile_id=compute_workbook_profile_id(
                self.content.content_id, "test_profiler", "1.0.0"
            ),
            content_id=self.content.content_id,
            profiler_name="test_profiler",
            profiler_version="1.0.0",
            declared_extension=".xlsx",
            detected_format=DetectedFormat.OOXML_XLSX,
            extension_format_agree=True,
            status=ProfileStatus.COMPLETED,
            profiling_run_id=self.run_id,
            profiled_at=utcnow(),
            reader_backend="stdlib_ooxml_v1",
            sheet_count=1,
        )
        defaults.update(overrides)
        return WorkbookProfile(**defaults)


class TestWorkbookProfileIdentity(ProfileRepositoryTestBase):
    def test_id_is_deterministic_from_identity_tuple(self) -> None:
        id1 = compute_workbook_profile_id("content-a", "profiler-x", "1.0.0")
        id2 = compute_workbook_profile_id("content-a", "profiler-x", "1.0.0")
        self.assertEqual(id1, id2)

    def test_different_profiler_version_yields_different_id(self) -> None:
        id1 = compute_workbook_profile_id("content-a", "profiler-x", "1.0.0")
        id2 = compute_workbook_profile_id("content-a", "profiler-x", "2.0.0")
        self.assertNotEqual(id1, id2)

    def test_different_content_yields_different_id(self) -> None:
        id1 = compute_workbook_profile_id("content-a", "profiler-x", "1.0.0")
        id2 = compute_workbook_profile_id("content-b", "profiler-x", "1.0.0")
        self.assertNotEqual(id1, id2)


class TestWorkbookProfileRepository(ProfileRepositoryTestBase):
    def test_upsert_then_get_roundtrip(self) -> None:
        profile = self._make_profile()
        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, profile)
        fetched = self.wb_repo.get(self.conn, profile.workbook_profile_id)
        self.assertEqual(fetched.content_id, profile.content_id)
        self.assertEqual(fetched.detected_format, DetectedFormat.OOXML_XLSX)
        self.assertEqual(fetched.status, ProfileStatus.COMPLETED)

    def test_get_by_identity(self) -> None:
        profile = self._make_profile()
        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, profile)
        fetched = self.wb_repo.get_by_identity(
            self.conn,
            content_id=self.content.content_id,
            profiler_name="test_profiler",
            profiler_version="1.0.0",
        )
        self.assertEqual(fetched.workbook_profile_id, profile.workbook_profile_id)

    def test_upsert_replaces_existing_row_no_duplicate(self) -> None:
        profile = self._make_profile(sheet_count=1, metadata={"pass": "first"})
        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, profile)

        updated = self._make_profile(sheet_count=5, metadata={"pass": "second"})
        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, updated)

        all_rows = self.wb_repo.list(self.conn)
        self.assertEqual(len(all_rows), 1)
        self.assertEqual(all_rows[0].sheet_count, 5)
        self.assertEqual(all_rows[0].metadata, {"pass": "second"})

    def test_require_missing_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.wb_repo.require(self.conn, "nonexistent-id")

    def test_list_filters_by_status(self) -> None:
        completed = self._make_profile(status=ProfileStatus.COMPLETED)
        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, completed)
        only_failed = self.wb_repo.list(self.conn, status=ProfileStatus.FAILED)
        self.assertEqual(only_failed, [])
        only_completed = self.wb_repo.list(self.conn, status=ProfileStatus.COMPLETED)
        self.assertEqual(len(only_completed), 1)

    def test_list_unprofiled_content_ids_excludes_already_profiled(self) -> None:
        from data_compass.storage.archive_repository import (
            ArchiveObjectRepository,
            compute_archive_id,
        )
        from data_compass.domain.source import ArchiveObject, ArchiveStatus

        archive_repo = ArchiveObjectRepository()
        with transaction(self.conn):
            archive_repo.create(
                self.conn,
                ArchiveObject(
                    archive_id=compute_archive_id(self.content.content_id),
                    content_id=self.content.content_id,
                    archive_relative_path="x.xlsx",
                    algorithm="sha256",
                    digest="a" * 64,
                    size_bytes=1000,
                    status=ArchiveStatus.VERIFIED,
                    archived_at=utcnow(),
                ),
            )

        pending_before = self.wb_repo.list_unprofiled_content_ids(
            self.conn, profiler_name="test_profiler", profiler_version="1.0.0"
        )
        self.assertEqual(pending_before, [self.content.content_id])

        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, self._make_profile())

        pending_after = self.wb_repo.list_unprofiled_content_ids(
            self.conn, profiler_name="test_profiler", profiler_version="1.0.0"
        )
        self.assertEqual(pending_after, [])

        # A DIFFERENT profiler identity should still see it as pending.
        pending_other_profiler = self.wb_repo.list_unprofiled_content_ids(
            self.conn, profiler_name="other_profiler", profiler_version="1.0.0"
        )
        self.assertEqual(pending_other_profiler, [self.content.content_id])


class TestWorksheetProfileRepository(ProfileRepositoryTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.profile = self._make_profile()
        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, self.profile)

    def _make_sheet(self, sheet_index: int, **overrides) -> WorksheetProfile:
        defaults = dict(
            worksheet_profile_id=compute_worksheet_profile_id(
                self.profile.workbook_profile_id, sheet_index
            ),
            workbook_profile_id=self.profile.workbook_profile_id,
            sheet_index=sheet_index,
            sheet_name=f"Sheet{sheet_index}",
            visibility=SheetVisibility.VISIBLE,
            is_empty=False,
        )
        defaults.update(overrides)
        return WorksheetProfile(**defaults)

    def test_replace_all_for_workbook_then_list(self) -> None:
        sheets = [self._make_sheet(0), self._make_sheet(1)]
        with transaction(self.conn):
            self.ws_repo.replace_all_for_workbook(
                self.conn, self.profile.workbook_profile_id, sheets
            )
        listed = self.ws_repo.list_by_workbook(self.conn, self.profile.workbook_profile_id)
        self.assertEqual(len(listed), 2)
        self.assertEqual([s.sheet_name for s in listed], ["Sheet0", "Sheet1"])

    def test_replace_all_for_workbook_clears_stale_rows(self) -> None:
        with transaction(self.conn):
            self.ws_repo.replace_all_for_workbook(
                self.conn, self.profile.workbook_profile_id, [self._make_sheet(0)]
            )
        with transaction(self.conn):
            self.ws_repo.replace_all_for_workbook(
                self.conn,
                self.profile.workbook_profile_id,
                [self._make_sheet(0, sheet_name="Renamed")],
            )
        listed = self.ws_repo.list_by_workbook(self.conn, self.profile.workbook_profile_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0].sheet_name, "Renamed")

    def test_require_missing_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.ws_repo.require(self.conn, "nonexistent-id")


class TestProfileWarningRepository(ProfileRepositoryTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.profile = self._make_profile()
        with transaction(self.conn):
            self.wb_repo.upsert(self.conn, self.profile)

    def test_replace_all_for_workbook_then_list(self) -> None:
        warning = ProfileWarning(
            warning_id=new_id(),
            workbook_profile_id=self.profile.workbook_profile_id,
            code="test_code",
            message="test message",
            occurred_at=utcnow(),
            context={"k": "v"},
        )
        with transaction(self.conn):
            self.warn_repo.replace_all_for_workbook(
                self.conn, self.profile.workbook_profile_id, [warning]
            )
        listed = self.warn_repo.list_by_workbook(self.conn, self.profile.workbook_profile_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0].code, "test_code")
        self.assertEqual(listed[0].context, {"k": "v"})

    def test_list_by_worksheet_scopes_correctly(self) -> None:
        ws_id = compute_worksheet_profile_id(self.profile.workbook_profile_id, 0)
        # profile_warnings.worksheet_profile_id has a real FK to
        # worksheet_profiles -- a sheet-scoped warning requires the
        # worksheet profile row to actually exist first.
        ws_repo = WorksheetProfileRepository()
        sheet = WorksheetProfile(
            worksheet_profile_id=ws_id,
            workbook_profile_id=self.profile.workbook_profile_id,
            sheet_index=0,
            sheet_name="Sheet0",
            visibility=SheetVisibility.VISIBLE,
            is_empty=True,
        )
        with transaction(self.conn):
            ws_repo.replace_all_for_workbook(self.conn, self.profile.workbook_profile_id, [sheet])

        workbook_level = ProfileWarning(
            warning_id=new_id(), workbook_profile_id=self.profile.workbook_profile_id,
            code="wb_level", message="m", occurred_at=utcnow(),
        )
        sheet_level = ProfileWarning(
            warning_id=new_id(), workbook_profile_id=self.profile.workbook_profile_id,
            worksheet_profile_id=ws_id, code="sheet_level", message="m", occurred_at=utcnow(),
        )
        with transaction(self.conn):
            self.warn_repo.replace_all_for_workbook(
                self.conn, self.profile.workbook_profile_id, [workbook_level, sheet_level]
            )
        by_workbook = self.warn_repo.list_by_workbook(self.conn, self.profile.workbook_profile_id)
        self.assertEqual(len(by_workbook), 2)
        by_worksheet = self.warn_repo.list_by_worksheet(self.conn, ws_id)
        self.assertEqual(len(by_worksheet), 1)
        self.assertEqual(by_worksheet[0].code, "sheet_level")


if __name__ == "__main__":
    unittest.main()
