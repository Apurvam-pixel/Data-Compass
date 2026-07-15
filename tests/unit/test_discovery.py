"""Recursive discovery tests: nested folders, Unicode filenames, ignored
files, unsupported/candidate classification, and excluded-path pruning
(workspace self-ingestion protection at the discovery-walker level)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from data_compass.domain.source import FileClassification
from data_compass.infra.discovery import classify_filename, discover


class TestClassifyFilename(unittest.TestCase):
    def test_candidate_data_extensions(self) -> None:
        for name in ("a.xlsx", "a.XLSX", "a.xlsm", "a.xls", "a.csv"):
            with self.subTest(name=name):
                self.assertEqual(classify_filename(name), FileClassification.CANDIDATE_DATA)

    def test_unsupported_extension(self) -> None:
        self.assertEqual(classify_filename("notes.txt"), FileClassification.UNSUPPORTED)
        self.assertEqual(classify_filename("data.json"), FileClassification.UNSUPPORTED)

    def test_ignored_os_junk_filenames(self) -> None:
        for name in (".DS_Store", "Thumbs.db", "desktop.ini", ".directory"):
            with self.subTest(name=name):
                self.assertEqual(classify_filename(name), FileClassification.IGNORED)


class TestDiscover(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.root = self.tmp_path / "source"
        self.root.mkdir()

    def test_recursive_discovery_finds_nested_files(self) -> None:
        (self.root / "Competitor Research" / "XYZ Exports").mkdir(parents=True)
        (self.root / "Competitor Research" / "XYZ Exports" / "UAE Customers.xlsx").write_bytes(
            b"data"
        )
        entries, counters = discover(self.root)
        self.assertEqual(len(entries), 1)
        self.assertEqual(
            entries[0].relative_path, "Competitor Research/XYZ Exports/UAE Customers.xlsx"
        )
        self.assertEqual(entries[0].classification, FileClassification.CANDIDATE_DATA)
        self.assertEqual(counters.files_candidate, 1)

    def test_unicode_filenames_preserved(self) -> None:
        name = "ünïcödé Ñame 日本語.csv"
        (self.root / name).write_bytes(b"csv data")
        entries, _ = discover(self.root)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].filename, name)
        self.assertEqual(entries[0].relative_path, name)

    def test_ignored_files_never_appear_in_entries(self) -> None:
        (self.root / ".DS_Store").write_bytes(b"junk")
        (self.root / "Thumbs.db").write_bytes(b"junk")
        entries, counters = discover(self.root)
        self.assertEqual(entries, [])
        self.assertEqual(counters.files_ignored, 2)

    def test_unsupported_files_are_still_registered(self) -> None:
        (self.root / "Notes.txt").write_bytes(b"plain text")
        entries, counters = discover(self.root)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].classification, FileClassification.UNSUPPORTED)
        self.assertEqual(counters.files_unsupported, 1)

    def test_candidate_and_unsupported_counted_separately(self) -> None:
        (self.root / "data.csv").write_bytes(b"a,b,c")
        (self.root / "readme.txt").write_bytes(b"hello")
        entries, counters = discover(self.root)
        self.assertEqual(counters.files_candidate, 1)
        self.assertEqual(counters.files_unsupported, 1)
        self.assertEqual(len(entries), 2)

    def test_excluded_absolute_path_is_pruned_entirely(self) -> None:
        excluded = self.root / "DataCompassWorkspace"
        (excluded / "database").mkdir(parents=True)
        (excluded / "database" / "data_compass.db").write_bytes(b"sqlite")
        (self.root / "real_data.csv").write_bytes(b"a,b,c")

        entries, counters = discover(self.root, excluded_absolute_paths=(excluded,))
        relative_paths = {e.relative_path for e in entries}
        self.assertIn("real_data.csv", relative_paths)
        self.assertNotIn("DataCompassWorkspace/database/data_compass.db", relative_paths)
        self.assertEqual(counters.directories_skipped_excluded, 1)

    def test_deterministic_ordering_within_a_directory(self) -> None:
        for name in ("charlie.csv", "alpha.csv", "bravo.csv"):
            (self.root / name).write_bytes(b"x")
        entries, _ = discover(self.root)
        names = [e.filename for e in entries]
        self.assertEqual(names, sorted(names))

    def test_directory_symlink_is_not_followed(self) -> None:
        target = self.tmp_path / "outside_target"
        target.mkdir()
        (target / "should_not_be_seen.csv").write_bytes(b"x")
        link = self.root / "linked_dir"
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not supported on this filesystem/platform")

        entries, _ = discover(self.root)
        relative_paths = {e.relative_path for e in entries}
        self.assertFalse(any("should_not_be_seen" in p for p in relative_paths))

    def test_broken_symlink_reported_as_error_entry_not_raised(self) -> None:
        missing_target = self.tmp_path / "does_not_exist_target.csv"
        link = self.root / "broken_link.csv"
        try:
            os.symlink(missing_target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks not supported on this filesystem/platform")

        entries, counters = discover(self.root)
        self.assertEqual(len(entries), 1)
        self.assertIsNotNone(entries[0].error)
        self.assertEqual(counters.files_errored, 1)

    def test_empty_source_root_produces_no_entries(self) -> None:
        entries, counters = discover(self.root)
        self.assertEqual(entries, [])
        self.assertEqual(counters.files_candidate, 0)
        self.assertEqual(counters.files_unsupported, 0)


if __name__ == "__main__":
    unittest.main()
