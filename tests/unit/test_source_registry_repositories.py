"""Repository-layer tests for the source-custody registry: source roots,
content objects, source observations, and archive objects -- including
the five identity-model scenarios from docs/SOURCE_CUSTODY.md:

  A. exact duplicate copy (two paths, identical bytes)
  B. same filename, different bytes (not the same content)
  C. same relative path changes later (history preserved)
  D. same content renamed/moved (recognized as shared content)
  E. idempotent re-scan (no meaningless duplicate rows)
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.runs import ProcessingRun, RunStatus
from data_compass.domain.source import (
    ArchiveObject,
    ArchiveStatus,
    FileClassification,
    ObservationOutcome,
    SourceObservation,
    SourceRoot,
)
from data_compass.exceptions import NotFoundError
from data_compass.identifiers import new_id, utcnow
from data_compass.storage.archive_repository import ArchiveObjectRepository, compute_archive_id
from data_compass.storage.content_repository import ContentObjectRepository, compute_content_id
from data_compass.storage.database import bootstrap_database, transaction
from data_compass.storage.runs_repository import RunRepository
from data_compass.storage.source_observation_repository import SourceObservationRepository
from data_compass.storage.source_root_repository import SourceRootRepository


class RepositoryTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        db_file = self.tmp_path / "db" / "data_compass.db"

        self.conn = bootstrap_database(db_file)
        self.addCleanup(self.conn.close)

        self.root_repo = SourceRootRepository()
        self.content_repo = ContentObjectRepository()
        self.obs_repo = SourceObservationRepository()
        self.archive_repo = ArchiveObjectRepository()
        self.run_repo = RunRepository()

        self.run = ProcessingRun(
            run_id=new_id(), run_type="source_scan", status=RunStatus.RUNNING, created_at=utcnow()
        )
        with transaction(self.conn):
            self.run_repo.create(self.conn, self.run)

        self.source_root = SourceRoot(
            source_root_id=new_id(),
            label="Test Root",
            root_path="/tmp/does-not-matter",
            created_at=utcnow(),
        )
        with transaction(self.conn):
            self.root_repo.create(self.conn, self.source_root)

    def _make_observation(self, *, relative_path: str, content_id: str | None, **overrides):
        now = utcnow()
        defaults = dict(
            observation_id=new_id(),
            source_root_id=self.source_root.source_root_id,
            relative_path=relative_path,
            filename=relative_path.rsplit("/", 1)[-1],
            extension="." + relative_path.rsplit(".", 1)[-1] if "." in relative_path else "",
            file_classification=FileClassification.CANDIDATE_DATA,
            content_id=content_id,
            observed_size_bytes=10,
            observed_mtime=now,
            discovery_run_id=self.run.run_id,
            discovered_at=now,
            last_confirmed_at=now,
            last_confirmed_run_id=self.run.run_id,
            outcome=ObservationOutcome.REGISTERED,
            is_current=True,
        )
        defaults.update(overrides)
        return SourceObservation(**defaults)


class TestSourceRootRepository(RepositoryTestBase):
    def test_create_and_get_roundtrip(self) -> None:
        fetched = self.root_repo.get(self.conn, self.source_root.source_root_id)
        self.assertEqual(fetched, self.source_root)

    def test_get_by_label(self) -> None:
        fetched = self.root_repo.get_by_label(self.conn, "Test Root")
        self.assertEqual(fetched.source_root_id, self.source_root.source_root_id)

    def test_duplicate_label_violates_unique_constraint(self) -> None:
        dup = SourceRoot(
            source_root_id=new_id(), label="Test Root", root_path="/other", created_at=utcnow()
        )
        with self.assertRaises(Exception):
            with transaction(self.conn):
                self.root_repo.create(self.conn, dup)

    def test_require_missing_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.root_repo.require(self.conn, "nonexistent-id")

    def test_set_active_toggles_flag(self) -> None:
        with transaction(self.conn):
            self.root_repo.set_active(self.conn, self.source_root.source_root_id, False)
        toggled = self.root_repo.require(self.conn, self.source_root.source_root_id)
        self.assertFalse(toggled.active)
        with transaction(self.conn):
            self.root_repo.set_active(self.conn, self.source_root.source_root_id, True)
        toggled_back = self.root_repo.require(self.conn, self.source_root.source_root_id)
        self.assertTrue(toggled_back.active)

    def test_list_active_root_paths(self) -> None:
        paths = self.root_repo.list_active_root_paths(self.conn)
        self.assertEqual(paths, ["/tmp/does-not-matter"])


class TestContentObjectRepository(RepositoryTestBase):
    def test_get_or_create_is_deterministic_and_idempotent(self) -> None:
        with transaction(self.conn):
            first, created_first = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="abc123", size_bytes=100
            )
        with transaction(self.conn):
            second, created_second = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="abc123", size_bytes=100
            )
        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.content_id, second.content_id)
        self.assertEqual(first.content_id, compute_content_id("sha256", "abc123"))

    def test_different_digest_produces_different_content_id(self) -> None:
        with transaction(self.conn):
            a, _ = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="aaa", size_bytes=1
            )
            b, _ = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="bbb", size_bytes=1
            )
        self.assertNotEqual(a.content_id, b.content_id)

    def test_get_by_fingerprint(self) -> None:
        with transaction(self.conn):
            created, _ = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="ccc", size_bytes=5
            )
        fetched = self.content_repo.get_by_fingerprint(self.conn, "sha256", "ccc")
        self.assertEqual(fetched.content_id, created.content_id)


class TestSourceObservationIdentityModel(RepositoryTestBase):
    """Exercises the five identity-model scenarios explicitly."""

    def setUp(self) -> None:
        super().setUp()
        with transaction(self.conn):
            self.content_x, _ = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="content-x", size_bytes=10
            )
            self.content_y, _ = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="content-y", size_bytes=20
            )

    def test_scenario_a_exact_duplicate_at_two_paths(self) -> None:
        obs1 = self._make_observation(
            relative_path="folder1/file.csv", content_id=self.content_x.content_id
        )
        obs2 = self._make_observation(
            relative_path="folder2/copy.csv", content_id=self.content_x.content_id
        )
        with transaction(self.conn):
            self.obs_repo.create(self.conn, obs1)
            self.obs_repo.create(self.conn, obs2)

        dupes = self.obs_repo.find_duplicate_content_ids(self.conn)
        self.assertEqual(dupes, [(self.content_x.content_id, 2)])
        locations = self.obs_repo.list_by_content_id(self.conn, self.content_x.content_id)
        self.assertEqual(
            {o.relative_path for o in locations}, {"folder1/file.csv", "folder2/copy.csv"}
        )

    def test_scenario_b_same_filename_different_bytes_are_distinct_content(self) -> None:
        obs1 = self._make_observation(
            relative_path="a/report.csv", content_id=self.content_x.content_id
        )
        obs2 = self._make_observation(
            relative_path="b/report.csv", content_id=self.content_y.content_id
        )
        with transaction(self.conn):
            self.obs_repo.create(self.conn, obs1)
            self.obs_repo.create(self.conn, obs2)

        self.assertEqual(self.obs_repo.find_duplicate_content_ids(self.conn), [])
        root_id = self.source_root.source_root_id
        fetched_a = self.obs_repo.get_current(self.conn, root_id, "a/report.csv")
        fetched_b = self.obs_repo.get_current(self.conn, root_id, "b/report.csv")
        self.assertNotEqual(fetched_a.content_id, fetched_b.content_id)

    def test_scenario_c_same_path_changes_later_preserves_history(self) -> None:
        obs_v1 = self._make_observation(
            relative_path="data.csv", content_id=self.content_x.content_id
        )
        with transaction(self.conn):
            self.obs_repo.create(self.conn, obs_v1)

        with transaction(self.conn):
            self.obs_repo.mark_not_current(self.conn, obs_v1.observation_id)
            obs_v2 = self._make_observation(
                relative_path="data.csv", content_id=self.content_y.content_id
            )
            self.obs_repo.create(self.conn, obs_v2)

        root_id = self.source_root.source_root_id
        history = self.obs_repo.list_by_root(self.conn, root_id, current_only=False)
        current = self.obs_repo.list_by_root(self.conn, root_id, current_only=True)
        self.assertEqual(len(history), 2)
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0].content_id, self.content_y.content_id)
        old_row = self.obs_repo.get(self.conn, obs_v1.observation_id)
        self.assertFalse(old_row.is_current)
        self.assertEqual(old_row.content_id, self.content_x.content_id)  # never rewritten

    def test_scenario_d_moved_or_renamed_identical_content_shares_content_id(self) -> None:
        original = self._make_observation(
            relative_path="Old Folder/file.csv", content_id=self.content_x.content_id
        )
        with transaction(self.conn):
            self.obs_repo.create(self.conn, original)

        moved = self._make_observation(
            relative_path="New Folder/renamed.csv", content_id=self.content_x.content_id
        )
        with transaction(self.conn):
            self.obs_repo.create(self.conn, moved)

        locations = self.obs_repo.list_by_content_id(self.conn, self.content_x.content_id)
        self.assertEqual(len(locations), 2)
        self.assertEqual(
            {o.relative_path for o in locations},
            {"Old Folder/file.csv", "New Folder/renamed.csv"},
        )

    def test_scenario_e_idempotent_rescan_does_not_duplicate_rows(self) -> None:
        obs = self._make_observation(
            relative_path="stable.csv", content_id=self.content_x.content_id
        )
        with transaction(self.conn):
            self.obs_repo.create(self.conn, obs)

        # Simulate a later scan confirming the same content at the same path.
        with transaction(self.conn):
            self.obs_repo.update_confirmation(
                self.conn,
                obs.observation_id,
                last_confirmed_at=utcnow().isoformat(),
                last_confirmed_run_id=self.run.run_id,
            )

        root_id = self.source_root.source_root_id
        all_rows = self.obs_repo.list_by_root(self.conn, root_id, current_only=False)
        self.assertEqual(len(all_rows), 1)
        refreshed = self.obs_repo.get(self.conn, obs.observation_id)
        self.assertEqual(refreshed.content_id, self.content_x.content_id)
        self.assertTrue(refreshed.is_current)

    def test_failed_observation_supersedes_but_preserves_history(self) -> None:
        obs = self._make_observation(
            relative_path="flaky.csv", content_id=self.content_x.content_id
        )
        with transaction(self.conn):
            self.obs_repo.create(self.conn, obs)

        with transaction(self.conn):
            self.obs_repo.mark_not_current(self.conn, obs.observation_id)
            failed = self._make_observation(
                relative_path="flaky.csv",
                content_id=None,
                outcome=ObservationOutcome.FAILED,
                observed_size_bytes=None,
                observed_mtime=None,
                failure_category="io_error",
                failure_code="read_error",
                failure_message="permission denied",
            )
            self.obs_repo.create(self.conn, failed)

        root_id = self.source_root.source_root_id
        current = self.obs_repo.get_current(self.conn, root_id, "flaky.csv")
        self.assertEqual(current.outcome, ObservationOutcome.FAILED)
        self.assertIsNone(current.content_id)
        history = self.obs_repo.list_by_root(self.conn, root_id, current_only=False)
        self.assertEqual(len(history), 2)


class TestArchiveObjectRepository(RepositoryTestBase):
    def setUp(self) -> None:
        super().setUp()
        with transaction(self.conn):
            self.content, _ = self.content_repo.get_or_create(
                self.conn, algorithm="sha256", digest="archived-content", size_bytes=42
            )

    def test_create_and_get_by_content_id(self) -> None:
        archive_id = compute_archive_id(self.content.content_id)
        archive = ArchiveObject(
            archive_id=archive_id,
            content_id=self.content.content_id,
            archive_relative_path="sha256/aa/bb/archived-content.csv",
            algorithm="sha256",
            digest="archived-content",
            size_bytes=42,
            status=ArchiveStatus.VERIFIED,
            archived_at=utcnow(),
        )
        with transaction(self.conn):
            self.archive_repo.create(self.conn, archive)

        fetched = self.archive_repo.get_by_content_id(self.conn, self.content.content_id)
        self.assertEqual(fetched.archive_id, archive_id)

    def test_update_status_to_corrupt(self) -> None:
        archive_id = compute_archive_id(self.content.content_id)
        archive = ArchiveObject(
            archive_id=archive_id,
            content_id=self.content.content_id,
            archive_relative_path="sha256/aa/bb/archived-content.csv",
            algorithm="sha256",
            digest="archived-content",
            size_bytes=42,
            status=ArchiveStatus.VERIFIED,
            archived_at=utcnow(),
        )
        with transaction(self.conn):
            self.archive_repo.create(self.conn, archive)
        with transaction(self.conn):
            self.archive_repo.update_status(
                self.conn,
                archive_id,
                status=ArchiveStatus.CORRUPT,
                last_verified_at=utcnow().isoformat(),
            )
        updated = self.archive_repo.get(self.conn, archive_id)
        self.assertEqual(updated.status, ArchiveStatus.CORRUPT)

    def test_require_missing_raises_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.archive_repo.require(self.conn, "nonexistent")


if __name__ == "__main__":
    unittest.main()
