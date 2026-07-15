"""SourceScanService integration tests: full discovery/fingerprint/
archive/registry orchestration, idempotent re-scanning, change
detection, isolated-failure warning policy, and archive integrity
failure handling."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from data_compass.config.paths import WorkspaceLayout
from data_compass.domain.runs import RunStatus
from data_compass.exceptions import ValidationError
from data_compass.infra.archive_store import ArchiveIntegrityError
from data_compass.services.run_service import RunService
from data_compass.services.source_root_service import SourceRootService
from data_compass.services.source_scan_service import SourceScanService
from data_compass.storage.database import apply_migrations, get_connection
from data_compass.storage.source_observation_repository import SourceObservationRepository


class TestSourceScanServiceBase(unittest.TestCase):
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

        self.source_dir = self.tmp_path / "CompanySource"
        self.source_dir.mkdir()
        self.root = self.root_svc.register(label="Company Source", root_path=self.source_dir)

    def _current_observations(self):
        conn = get_connection(self.workspace.database_file)
        try:
            repo = SourceObservationRepository()
            return repo.list_by_root(conn, self.root.source_root_id, current_only=True)
        finally:
            conn.close()


class TestFreshScan(TestSourceScanServiceBase):
    def test_scan_registers_all_discovered_files(self) -> None:
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        (self.source_dir / "Notes.txt").write_bytes(b"unsupported")
        result = self.scan_svc.scan(self.root.source_root_id)
        self.assertEqual(result.status, RunStatus.COMPLETED)
        self.assertEqual(result.counters["registered"], 2)
        self.assertEqual(result.counters["candidate_data"], 1)
        self.assertEqual(result.counters["unsupported"], 1)
        self.assertEqual(len(self._current_observations()), 2)

    def test_scan_archives_files_by_default(self) -> None:
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        result = self.scan_svc.scan(self.root.source_root_id)
        self.assertEqual(result.counters["archived_new"], 1)
        archived_files = list(self.workspace.source_archive.rglob("*.xlsx"))
        self.assertEqual(len(archived_files), 1)

    def test_scan_with_no_archive_flag_skips_archiving(self) -> None:
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        result = self.scan_svc.scan(self.root.source_root_id, archive=False)
        self.assertEqual(result.counters["archived_new"], 0)
        self.assertEqual(result.counters["archived_reused"], 0)
        archived_files = list(self.workspace.source_archive.rglob("*.xlsx"))
        self.assertEqual(archived_files, [])
        self.assertEqual(len(self._current_observations()), 1)

    def test_scan_never_modifies_source_file_bytes(self) -> None:
        path = self.source_dir / "Customers.xlsx"
        path.write_bytes(b"original-bytes")
        self.scan_svc.scan(self.root.source_root_id)
        self.assertEqual(path.read_bytes(), b"original-bytes")

    def test_source_root_missing_at_scan_time_fails_run(self) -> None:
        import shutil

        shutil.rmtree(self.source_dir)
        result = self.scan_svc.scan(self.root.source_root_id)
        self.assertEqual(result.status, RunStatus.FAILED)

    def test_scanning_inactive_source_root_raises_validation_error(self) -> None:
        self.root_svc.deactivate(self.root.source_root_id)
        with self.assertRaises(ValidationError):
            self.scan_svc.scan(self.root.source_root_id)


class TestIdempotentRescan(TestSourceScanServiceBase):
    def test_rescan_unchanged_files_reconfirms_without_duplicates(self) -> None:
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        first = self.scan_svc.scan(self.root.source_root_id)
        second = self.scan_svc.scan(self.root.source_root_id)

        self.assertEqual(first.counters["registered"], 1)
        self.assertEqual(second.counters["registered"], 0)
        self.assertEqual(second.counters["reconfirmed"], 1)
        self.assertEqual(second.counters["archived_reused"], 1)
        self.assertEqual(len(self._current_observations()), 1)

    def test_changed_file_content_supersedes_and_preserves_history(self) -> None:
        path = self.source_dir / "Customers.xlsx"
        path.write_bytes(b"version-one")
        self.scan_svc.scan(self.root.source_root_id)

        path.write_bytes(b"version-two-different-length")
        result = self.scan_svc.scan(self.root.source_root_id)

        self.assertEqual(result.counters["superseded"], 1)
        self.assertEqual(result.counters["registered"], 1)

        conn = get_connection(self.workspace.database_file)
        try:
            repo = SourceObservationRepository()
            history = repo.list_by_root(conn, self.root.source_root_id, current_only=False)
            current = repo.list_by_root(conn, self.root.source_root_id, current_only=True)
        finally:
            conn.close()
        self.assertEqual(len(history), 2)
        self.assertEqual(len(current), 1)

    def test_renamed_identical_content_recognized_as_shared(self) -> None:
        original = self.source_dir / "original.csv"
        original.write_bytes(b"shared-bytes")
        self.scan_svc.scan(self.root.source_root_id)

        original.unlink()
        (self.source_dir / "renamed.csv").write_bytes(b"shared-bytes")
        result = self.scan_svc.scan(self.root.source_root_id)

        self.assertEqual(result.counters["registered"], 1)
        self.assertEqual(result.counters["archived_reused"], 1)

    def test_duplicate_content_at_two_paths_in_one_scan(self) -> None:
        (self.source_dir / "a.csv").write_bytes(b"identical-bytes")
        (self.source_dir / "b.csv").write_bytes(b"identical-bytes")
        result = self.scan_svc.scan(self.root.source_root_id)
        self.assertEqual(result.counters["registered"], 2)
        self.assertEqual(result.counters["archived_new"], 1)
        self.assertEqual(result.counters["archived_reused"], 1)


class TestFailureAndWarningPolicy(TestSourceScanServiceBase):
    def test_isolated_file_failure_produces_completed_with_warnings(self) -> None:
        good = self.source_dir / "good.csv"
        good.write_bytes(b"fine")
        bad = self.source_dir / "bad.csv"
        bad.write_bytes(b"also fine bytes")

        from data_compass.infra import fingerprint as fingerprint_mod

        original = fingerprint_mod.compute_fingerprint

        def flaky(path, *args, **kwargs):
            if Path(path).name == "bad.csv":
                raise fingerprint_mod.FingerprintReadError("simulated read failure")
            return original(path, *args, **kwargs)

        with mock.patch(
            "data_compass.services.source_scan_service.compute_fingerprint", side_effect=flaky
        ):
            result = self.scan_svc.scan(self.root.source_root_id)

        self.assertEqual(result.status, RunStatus.COMPLETED_WITH_WARNINGS)
        self.assertEqual(result.counters["failed"], 1)
        self.assertEqual(result.counters["registered"], 1)

    def test_archive_integrity_error_fails_the_run(self) -> None:
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        with mock.patch(
            "data_compass.services.source_scan_service.archive_store_write",
            side_effect=ArchiveIntegrityError("simulated corruption"),
        ):
            with self.assertRaises(ArchiveIntegrityError):
                self.scan_svc.scan(self.root.source_root_id)

        run_svc = RunService(self.workspace.database_file)
        runs = run_svc.list_runs()
        self.assertTrue(any(r.status == RunStatus.FAILED for r in runs))


class TestRunCountersAndAuditIntegration(TestSourceScanServiceBase):
    def test_run_summary_reflects_completed_scan(self) -> None:
        (self.source_dir / "Customers.xlsx").write_bytes(b"xlsx-bytes")
        result = self.scan_svc.scan(self.root.source_root_id)

        run_svc = RunService(self.workspace.database_file)
        run = run_svc.get_run(result.run_id)
        self.assertEqual(run.run_type, "source_scan")
        self.assertEqual(run.summary["registered"], 1)

        history = run_svc.run_history(result.run_id)
        event_types = [e.event_type for e in history]
        self.assertEqual(
            event_types,
            ["run_created", "run_started", "run_completed", "source_scan_summary"],
        )

    def test_scan_summary_audit_event_has_aggregate_counters_not_per_file(self) -> None:
        for i in range(5):
            (self.source_dir / f"file{i}.csv").write_bytes(f"content-{i}".encode())
        result = self.scan_svc.scan(self.root.source_root_id)

        from data_compass.storage.audit_repository import AuditEventRepository

        conn = get_connection(self.workspace.database_file)
        try:
            events = AuditEventRepository().list_for_run(conn, result.run_id)
        finally:
            conn.close()

        event_types = [e.event_type for e in events]
        self.assertEqual(event_types.count("source_scan_summary"), 1)
        summary_event = next(e for e in events if e.event_type == "source_scan_summary")
        self.assertEqual(summary_event.payload["registered"], 5)


if __name__ == "__main__":
    unittest.main()
