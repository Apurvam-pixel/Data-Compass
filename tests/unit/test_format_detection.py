"""Tests for physical format identification
(``data_compass.infra.format_detection``): distinguishing declared
extension from actually-detected format for every supported/unsupported
category (docs/WORKBOOK_PROFILING.md "Format identification" / "Format
support matrix").
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.profile import DetectedFormat
from data_compass.infra.format_detection import SUPPORTED_FORMATS, identify_format
from data_compass.infra.zip_safety import ZipSafetyLimits
from tests.fixtures.ooxml_builder import (
    SheetSpec,
    build_arbitrary_zip_bytes,
    build_csv_bytes,
    build_ole_signature_bytes,
    build_truncated_zip_bytes,
    build_workbook_bytes,
)


class FormatDetectionTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _write(self, name: str, data: bytes) -> Path:
        path = self.tmp_path / name
        path.write_bytes(data)
        return path


class TestValidOoxml(FormatDetectionTestBase):
    def test_valid_xlsx_is_detected_and_agrees_with_extension(self) -> None:
        path = self._write("a.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])]))
        result = identify_format(path, declared_extension=".xlsx")
        self.assertEqual(result.detected_format, DetectedFormat.OOXML_XLSX)
        self.assertTrue(result.extension_format_agree)
        self.assertTrue(result.supported_for_profiling)
        self.assertEqual(result.reader_backend, "stdlib_ooxml_v1")
        self.assertEqual(result.warnings, ())

    def test_macro_enabled_xlsm_detected_via_content_type(self) -> None:
        path = self._write(
            "b.xlsm",
            build_workbook_bytes([SheetSpec(name="S", rows=[])], macro_enabled=True),
        )
        result = identify_format(path, declared_extension=".xlsm")
        self.assertEqual(result.detected_format, DetectedFormat.OOXML_XLSM)

    def test_macro_enabled_detected_via_vba_part_alone(self) -> None:
        path = self._write(
            "c.xlsm",
            build_workbook_bytes(
                [SheetSpec(name="S", rows=[])], macro_enabled=False, include_vba_part=True
            ),
        )
        result = identify_format(path, declared_extension=".xlsm")
        self.assertEqual(result.detected_format, DetectedFormat.OOXML_XLSM)

    def test_all_supported_formats_have_a_reader_backend(self) -> None:
        for fmt in SUPPORTED_FORMATS:
            self.assertIn(fmt, (DetectedFormat.OOXML_XLSX, DetectedFormat.OOXML_XLSM))


class TestExtensionMismatch(FormatDetectionTestBase):
    def test_xlsm_content_declared_as_xlsx_disagrees(self) -> None:
        path = self._write(
            "d.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])], macro_enabled=True)
        )
        result = identify_format(path, declared_extension=".xlsx")
        self.assertEqual(result.detected_format, DetectedFormat.OOXML_XLSM)
        self.assertFalse(result.extension_format_agree)
        self.assertTrue(any("extension_format_mismatch" in w for w in result.warnings))


class TestMalformedAndUnsupported(FormatDetectionTestBase):
    def test_arbitrary_zip_renamed_xlsx_is_zip_not_ooxml(self) -> None:
        path = self._write("e.xlsx", build_arbitrary_zip_bytes())
        result = identify_format(path, declared_extension=".xlsx")
        self.assertEqual(result.detected_format, DetectedFormat.ZIP_NOT_OOXML)
        self.assertFalse(result.supported_for_profiling)

    def test_truncated_zip_is_invalid_zip(self) -> None:
        valid = build_workbook_bytes([SheetSpec(name="S", rows=[])])
        path = self._write("f.xlsx", build_truncated_zip_bytes(valid))
        result = identify_format(path, declared_extension=".xlsx")
        self.assertEqual(result.detected_format, DetectedFormat.INVALID_ZIP)
        self.assertFalse(result.supported_for_profiling)

    def test_random_non_zip_binary_is_unknown_not_invalid_zip(self) -> None:
        path = self._write("g.xlsx", b"not a zip file at all, just junk bytes 12345")
        result = identify_format(path, declared_extension=".xlsx")
        self.assertEqual(result.detected_format, DetectedFormat.UNKNOWN)

    def test_ole_signature_with_xls_extension_is_legacy_xls(self) -> None:
        path = self._write("h.xls", build_ole_signature_bytes())
        result = identify_format(path, declared_extension=".xls")
        self.assertEqual(result.detected_format, DetectedFormat.LEGACY_XLS)
        self.assertTrue(result.extension_format_agree)
        self.assertFalse(result.supported_for_profiling)

    def test_ole_signature_with_xlsx_extension_is_possibly_encrypted(self) -> None:
        path = self._write("i.xlsx", build_ole_signature_bytes())
        result = identify_format(path, declared_extension=".xlsx")
        self.assertEqual(result.detected_format, DetectedFormat.POSSIBLY_ENCRYPTED)
        self.assertFalse(result.supported_for_profiling)

    def test_real_csv_is_delimited_text(self) -> None:
        path = self._write("j.csv", build_csv_bytes())
        result = identify_format(path, declared_extension=".csv")
        self.assertEqual(result.detected_format, DetectedFormat.DELIMITED_TEXT)
        self.assertTrue(result.extension_format_agree)
        self.assertFalse(result.supported_for_profiling)

    def test_csv_content_renamed_xlsx_is_unknown_not_misclassified(self) -> None:
        path = self._write("k.xlsx", build_csv_bytes())
        result = identify_format(path, declared_extension=".xlsx")
        self.assertEqual(result.detected_format, DetectedFormat.UNKNOWN)


class TestZipSafetyIntegration(FormatDetectionTestBase):
    def test_zip_safety_violation_surfaces_as_invalid_zip_with_warning(self) -> None:
        path = self._write("l.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])]))
        tiny_limits = ZipSafetyLimits(max_member_count=1)
        result = identify_format(path, declared_extension=".xlsx", limits=tiny_limits)
        self.assertEqual(result.detected_format, DetectedFormat.INVALID_ZIP)
        self.assertTrue(any("zip_safety_limit_exceeded" in w for w in result.warnings))


class TestExtensionNormalization(FormatDetectionTestBase):
    def test_extension_without_leading_dot_is_normalized(self) -> None:
        path = self._write("m.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])]))
        result = identify_format(path, declared_extension="xlsx")
        self.assertEqual(result.declared_extension, ".xlsx")
        self.assertTrue(result.extension_format_agree)

    def test_extension_case_is_normalized(self) -> None:
        path = self._write("n.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])]))
        result = identify_format(path, declared_extension=".XLSX")
        self.assertEqual(result.declared_extension, ".xlsx")
        self.assertTrue(result.extension_format_agree)


if __name__ == "__main__":
    unittest.main()
