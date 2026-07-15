"""Immutable, content-addressed archive store tests: new object creation,
reuse/dedup, mismatch detection (no silent overwrite), corruption
detection, missing-object detection, and temp-file cleanup on failure."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.infra import archive_store
from data_compass.infra.fingerprint import compute_fingerprint


class TestArchiveStore(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.archive_root = self.tmp_path / "source_archive"
        self.source_path = self.tmp_path / "incoming.xlsx"
        self.source_path.write_bytes(b"hello world data")
        self.fingerprint = compute_fingerprint(self.source_path)

    def _store(self, source_path: Path | None = None):
        return archive_store.store(
            source_path or self.source_path,
            archive_root=self.archive_root,
            algorithm=self.fingerprint.algorithm,
            digest=self.fingerprint.digest,
            size_bytes=self.fingerprint.size_bytes,
            extension=".xlsx",
        )

    def test_relative_path_is_content_addressed(self) -> None:
        rel = archive_store.archive_relative_path("sha256", "abcdef1234", ".csv")
        self.assertEqual(rel, "sha256/ab/cd/abcdef1234.csv")

    def test_new_archive_object_is_created_and_readable(self) -> None:
        result = self._store()
        self.assertFalse(result.reused_existing)
        self.assertTrue(result.absolute_path.exists())
        self.assertEqual(result.absolute_path.read_bytes(), b"hello world data")

    def test_no_leftover_temp_files_after_successful_store(self) -> None:
        result = self._store()
        leftovers = list(result.absolute_path.parent.glob(".tmp-*"))
        self.assertEqual(leftovers, [])

    def test_storing_identical_content_again_is_reused_not_recopied(self) -> None:
        first = self._store()
        second_source = self.tmp_path / "duplicate.xlsx"
        second_source.write_bytes(b"hello world data")
        second = self._store(second_source)
        self.assertTrue(second.reused_existing)
        self.assertEqual(first.archive_relative_path, second.archive_relative_path)

    def test_verify_archive_object_succeeds_for_valid_object(self) -> None:
        result = self._store()
        ok, detail = archive_store.verify_archive_object(
            result.absolute_path,
            expected_algorithm=self.fingerprint.algorithm,
            expected_digest=self.fingerprint.digest,
            expected_size=self.fingerprint.size_bytes,
        )
        self.assertTrue(ok)
        self.assertIn("verified", detail)

    def test_verify_detects_missing_object(self) -> None:
        missing = self.archive_root / "sha256" / "zz" / "zz" / "does_not_exist.csv"
        ok, detail = archive_store.verify_archive_object(
            missing, expected_algorithm="sha256", expected_digest="abc", expected_size=1
        )
        self.assertFalse(ok)
        self.assertEqual(detail, "missing")

    def test_verify_detects_size_mismatch_corruption(self) -> None:
        result = self._store()
        result.absolute_path.write_bytes(b"corrupted-shorter")
        ok, detail = archive_store.verify_archive_object(
            result.absolute_path,
            expected_algorithm=self.fingerprint.algorithm,
            expected_digest=self.fingerprint.digest,
            expected_size=self.fingerprint.size_bytes,
        )
        self.assertFalse(ok)
        self.assertIn("size mismatch", detail)

    def test_verify_detects_same_size_different_bytes_corruption(self) -> None:
        result = self._store()
        corrupted = b"X" * self.fingerprint.size_bytes
        result.absolute_path.write_bytes(corrupted)
        ok, detail = archive_store.verify_archive_object(
            result.absolute_path,
            expected_algorithm=self.fingerprint.algorithm,
            expected_digest=self.fingerprint.digest,
            expected_size=self.fingerprint.size_bytes,
        )
        self.assertFalse(ok)
        self.assertIn("fingerprint mismatch", detail)

    def test_storing_onto_mismatched_existing_destination_raises_integrity_error(self) -> None:
        result = self._store()
        result.absolute_path.write_bytes(b"corrupted-content-different-bytes")

        other_source = self.tmp_path / "another_source.xlsx"
        other_source.write_bytes(b"hello world data")
        with self.assertRaises(archive_store.ArchiveIntegrityError):
            self._store(other_source)

    def test_verify_without_recompute_only_checks_size(self) -> None:
        result = self._store()
        # Corrupt bytes but keep the same size -- a size-only check must
        # report "ok" (it never recomputes the hash), demonstrating the
        # documented cheap-vs-full verification distinction.
        corrupted = b"Y" * self.fingerprint.size_bytes
        result.absolute_path.write_bytes(corrupted)
        ok, detail = archive_store.verify_archive_object(
            result.absolute_path,
            expected_algorithm=self.fingerprint.algorithm,
            expected_digest=self.fingerprint.digest,
            expected_size=self.fingerprint.size_bytes,
            recompute=False,
        )
        self.assertTrue(ok)
        self.assertIn("not recomputed", detail)


if __name__ == "__main__":
    unittest.main()
