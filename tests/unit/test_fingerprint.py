"""Streaming fingerprinting tests: known digests, chunking, zero-byte
files, and change-during-observation detection."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from data_compass.infra.fingerprint import (
    FingerprintReadError,
    UnstableFileError,
    compute_fingerprint,
    safe_extension,
)


class TestComputeFingerprint(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_known_content_matches_known_sha256_digest(self) -> None:
        path = self.tmp_path / "hello.txt"
        path.write_bytes(b"hello world")
        result = compute_fingerprint(path)
        self.assertEqual(result.algorithm, "sha256")
        self.assertEqual(result.digest, hashlib.sha256(b"hello world").hexdigest())
        self.assertEqual(result.size_bytes, len(b"hello world"))

    def test_zero_byte_file(self) -> None:
        path = self.tmp_path / "empty.txt"
        path.write_bytes(b"")
        result = compute_fingerprint(path)
        self.assertEqual(result.digest, hashlib.sha256(b"").hexdigest())
        self.assertEqual(result.size_bytes, 0)

    def test_chunked_hashing_matches_whole_file_hash_for_large_content(self) -> None:
        # Synthetic "large" file without an enormous test artifact: force a
        # tiny chunk size so a modest file still requires multiple reads,
        # proving the chunked code path produces the same digest as a
        # single-shot hash of the same bytes.
        content = (b"0123456789" * 10_000)  # 100,000 bytes
        path = self.tmp_path / "chunked.bin"
        path.write_bytes(content)
        result = compute_fingerprint(path, chunk_size=17)  # deliberately awkward chunk size
        self.assertEqual(result.digest, hashlib.sha256(content).hexdigest())
        self.assertEqual(result.size_bytes, len(content))

    def test_different_content_same_filename_produces_different_digest(self) -> None:
        path = self.tmp_path / "same_name.csv"
        path.write_bytes(b"version-one")
        digest_one = compute_fingerprint(path).digest
        path.write_bytes(b"version-two-different")
        digest_two = compute_fingerprint(path).digest
        self.assertNotEqual(digest_one, digest_two)

    def test_same_content_different_filename_produces_same_digest(self) -> None:
        path_a = self.tmp_path / "a.csv"
        path_b = self.tmp_path / "b.csv"
        path_a.write_bytes(b"identical bytes")
        path_b.write_bytes(b"identical bytes")
        self.assertEqual(compute_fingerprint(path_a).digest, compute_fingerprint(path_b).digest)

    def test_missing_file_raises_fingerprint_read_error(self) -> None:
        with self.assertRaises(FingerprintReadError):
            compute_fingerprint(self.tmp_path / "does_not_exist.csv")

    def test_file_changing_size_during_read_raises_unstable_file_error(self) -> None:
        path = self.tmp_path / "unstable.csv"
        path.write_bytes(b"initial content")

        real_stat = Path.stat
        call_count = {"n": 0}

        def flaky_stat(self_path, *args, **kwargs):
            call_count["n"] += 1
            result = real_stat(self_path, *args, **kwargs)
            if call_count["n"] == 2:
                # Simulate the "after" stat reporting a different size than
                # the "before" stat, as if the file changed mid-read.
                class _FakeStat:
                    st_size = result.st_size + 1
                    st_mtime = result.st_mtime

                return _FakeStat()
            return result

        with mock.patch.object(Path, "stat", flaky_stat):
            with self.assertRaises(UnstableFileError):
                compute_fingerprint(path)


class TestSafeExtension(unittest.TestCase):
    def test_lowercases_normal_extension(self) -> None:
        self.assertEqual(safe_extension("Report.XLSX"), ".xlsx")

    def test_no_extension_returns_empty_string(self) -> None:
        self.assertEqual(safe_extension("noext"), "")

    def test_unsafe_characters_fall_back_to_bin(self) -> None:
        self.assertEqual(safe_extension("file.a!b"), ".bin")

    def test_unicode_filename_with_normal_extension(self) -> None:
        self.assertEqual(safe_extension("ünïcödé Ñame 日本語.csv"), ".csv")


if __name__ == "__main__":
    unittest.main()
