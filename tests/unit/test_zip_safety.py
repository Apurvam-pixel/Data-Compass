"""Tests for ZIP-bomb / resource-exhaustion safeguards
(``data_compass.infra.zip_safety``): declared-size pre-check and the
bounded-read wrapper. See docs/WORKBOOK_PROFILING.md "Security
requirements".
"""

from __future__ import annotations

import io
import unittest
import zipfile

from data_compass.infra.zip_safety import (
    BoundedReader,
    ZipSafetyError,
    ZipSafetyLimits,
    check_archive_safety,
)


def _make_zip(members: dict[str, bytes]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    buf.seek(0)
    return buf


class TestCheckArchiveSafety(unittest.TestCase):
    def test_normal_archive_passes_default_limits(self) -> None:
        buf = _make_zip({"a.xml": b"<a/>", "b.xml": b"<b/>"})
        with zipfile.ZipFile(buf) as zf:
            check_archive_safety(zf)  # must not raise

    def test_member_count_limit_rejects(self) -> None:
        buf = _make_zip({f"m{i}.txt": b"x" for i in range(10)})
        with zipfile.ZipFile(buf) as zf:
            with self.assertRaises(ZipSafetyError):
                check_archive_safety(zf, ZipSafetyLimits(max_member_count=5))

    def test_member_uncompressed_size_limit_rejects(self) -> None:
        buf = _make_zip({"big.txt": b"x" * 1000})
        with zipfile.ZipFile(buf) as zf:
            with self.assertRaises(ZipSafetyError):
                check_archive_safety(zf, ZipSafetyLimits(max_member_uncompressed_size=100))

    def test_total_uncompressed_size_limit_rejects(self) -> None:
        buf = _make_zip({"a.txt": b"x" * 100, "b.txt": b"y" * 100})
        with zipfile.ZipFile(buf) as zf:
            with self.assertRaises(ZipSafetyError):
                check_archive_safety(zf, ZipSafetyLimits(max_total_uncompressed_size=150))

    def test_compression_ratio_limit_rejects(self) -> None:
        # Highly compressible content -> high ratio.
        buf = _make_zip({"repeat.txt": b"A" * 100_000})
        with zipfile.ZipFile(buf) as zf:
            with self.assertRaises(ZipSafetyError):
                check_archive_safety(zf, ZipSafetyLimits(max_compression_ratio=2.0))

    def test_generous_limits_never_reject_legitimate_small_archive(self) -> None:
        buf = _make_zip({"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<workbook/>"})
        with zipfile.ZipFile(buf) as zf:
            check_archive_safety(zf)  # default limits; must not raise


class TestBoundedReader(unittest.TestCase):
    def test_reads_within_limit_succeed(self) -> None:
        stream = io.BytesIO(b"hello world")
        reader = BoundedReader(stream, max_bytes=100, member_name="test")
        data = reader.read()
        self.assertEqual(data, b"hello world")

    def test_read_exceeding_limit_raises(self) -> None:
        stream = io.BytesIO(b"x" * 1000)
        reader = BoundedReader(stream, max_bytes=100, member_name="test")
        with self.assertRaises(ZipSafetyError):
            reader.read()

    def test_chunked_reads_accumulate_toward_limit(self) -> None:
        stream = io.BytesIO(b"x" * 300)
        reader = BoundedReader(stream, max_bytes=250, member_name="test")
        reader.read(100)
        reader.read(100)
        with self.assertRaises(ZipSafetyError):
            reader.read(100)  # cumulative 300 > 250

    def test_context_manager_closes_underlying_stream(self) -> None:
        stream = io.BytesIO(b"data")
        with BoundedReader(stream, max_bytes=100, member_name="test") as reader:
            reader.read()
        self.assertTrue(stream.closed)


if __name__ == "__main__":
    unittest.main()
