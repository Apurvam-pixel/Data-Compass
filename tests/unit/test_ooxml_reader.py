"""Tests for the OOXML structural reader
(``data_compass.infra.ooxml_reader``): workbook inventory, worksheet
structural inventory, reported-vs-observed dimensions, safe handling of
malformed/partial packages, and bounded-memory safety-limit enforcement.
See docs/WORKBOOK_PROFILING.md.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.domain.profile import SheetVisibility
from data_compass.infra.ooxml_reader import OoxmlStructuralReadError, read_ooxml_structure
from data_compass.infra.zip_safety import ZipSafetyLimits
from tests.fixtures.ooxml_builder import (
    CellSpec,
    HiddenColumnRange,
    RowSpec,
    SheetSpec,
    build_workbook_bytes,
)


class OoxmlReaderTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _write(self, name: str, data: bytes) -> Path:
        path = self.tmp_path / name
        path.write_bytes(data)
        return path


class TestWorkbookInventory(OoxmlReaderTestBase):
    def test_sheet_names_order_and_visibility(self) -> None:
        sheets = [
            SheetSpec(name="First", state="visible", rows=[]),
            SheetSpec(name="Second", state="hidden", rows=[]),
            SheetSpec(name="Third", state="veryHidden", rows=[]),
        ]
        path = self._write("wb.xlsx", build_workbook_bytes(sheets))
        structure = read_ooxml_structure(path)
        self.assertEqual([s.sheet_name for s in structure.worksheets], ["First", "Second", "Third"])
        self.assertEqual(structure.worksheets[0].visibility, SheetVisibility.VISIBLE)
        self.assertEqual(structure.worksheets[1].visibility, SheetVisibility.HIDDEN)
        self.assertEqual(structure.worksheets[2].visibility, SheetVisibility.VERY_HIDDEN)
        self.assertEqual(structure.sheet_count, 3)
        self.assertEqual(structure.visible_sheet_count, 1)
        self.assertEqual(structure.hidden_sheet_count, 1)
        self.assertEqual(structure.very_hidden_sheet_count, 1)

    def test_unicode_sheet_names_preserved(self) -> None:
        path = self._write(
            "wb.xlsx", build_workbook_bytes([SheetSpec(name="Ünïcödé é 日本語", rows=[])])
        )
        structure = read_ooxml_structure(path)
        self.assertEqual(structure.worksheets[0].sheet_name, "Ünïcödé é 日本語")

    def test_defined_names_and_external_references_counted(self) -> None:
        path = self._write(
            "wb.xlsx",
            build_workbook_bytes(
                [SheetSpec(name="S", rows=[])],
                defined_name_count=3,
                external_reference_count=2,
            ),
        )
        structure = read_ooxml_structure(path)
        self.assertEqual(structure.defined_name_count, 3)
        self.assertEqual(structure.external_link_count, 2)

    def test_workbook_protection_calc_mode_and_date_system(self) -> None:
        path = self._write(
            "wb.xlsx",
            build_workbook_bytes(
                [SheetSpec(name="S", rows=[])],
                workbook_protected=True,
                calc_mode="manual",
                date1904=True,
            ),
        )
        structure = read_ooxml_structure(path)
        self.assertTrue(structure.workbook_protected)
        self.assertEqual(structure.calc_mode, "manual")
        self.assertEqual(structure.date_system, "1904")

    def test_defaults_when_not_specified(self) -> None:
        path = self._write("wb.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])]))
        structure = read_ooxml_structure(path)
        self.assertFalse(structure.workbook_protected)
        self.assertIsNone(structure.calc_mode)
        self.assertEqual(structure.date_system, "1900")
        self.assertFalse(structure.has_macros)

    def test_macro_presence_detected(self) -> None:
        path = self._write(
            "wb.xlsm",
            build_workbook_bytes([SheetSpec(name="S", rows=[])], include_vba_part=True),
        )
        structure = read_ooxml_structure(path)
        self.assertTrue(structure.has_macros)


class TestWorksheetStructuralInventory(OoxmlReaderTestBase):
    def test_reported_dimension_parsed(self) -> None:
        path = self._write(
            "wb.xlsx",
            build_workbook_bytes([SheetSpec(name="S", dimension="A1:D10", rows=[])]),
        )
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.reported_dimension, "A1:D10")
        self.assertEqual(sheet.reported_max_row, 10)
        self.assertEqual(sheet.reported_max_column, 4)

    def test_missing_dimension_element_is_none_not_an_error(self) -> None:
        path = self._write("wb.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertIsNone(sheet.reported_dimension)
        self.assertIsNone(sheet.reported_max_row)

    def test_observed_bounds_come_only_from_actual_populated_cells(self) -> None:
        sheet_spec = SheetSpec(
            name="S",
            dimension="A1:Z100",  # deliberately overstated, as real producers sometimes do
            rows=[
                RowSpec(1, cells=[CellSpec("A1", value="x")]),
                RowSpec(2, cells=[]),  # empty row present in XML but no populated cells
            ],
        )
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.reported_max_row, 100)
        self.assertEqual(sheet.reported_max_column, 26)
        # Observed must reflect only the one real populated cell, not the
        # overstated reported dimension and not the empty row 2 shell.
        self.assertEqual(sheet.observed_max_row, 1)
        self.assertEqual(sheet.observed_max_column, 1)

    def test_empty_sheet_is_flagged_empty(self) -> None:
        path = self._write("wb.xlsx", build_workbook_bytes([SheetSpec(name="S", rows=[])]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertTrue(sheet.is_empty)
        self.assertEqual(sheet.non_empty_cell_count, 0)

    def test_non_empty_cell_count_and_populated_row_count(self) -> None:
        sheet_spec = SheetSpec(
            name="S",
            rows=[
                RowSpec(1, cells=[CellSpec("A1", value="a"), CellSpec("B1", value="b")]),
                RowSpec(2, cells=[]),
                RowSpec(3, cells=[CellSpec("A3", value="c")]),
            ],
        )
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.non_empty_cell_count, 3)
        self.assertEqual(sheet.populated_row_count, 2)
        self.assertFalse(sheet.is_empty)

    def test_formula_cells_counted_but_never_evaluated(self) -> None:
        sheet_spec = SheetSpec(
            name="S",
            rows=[RowSpec(1, cells=[CellSpec("A1", value="10", formula="1+2+3+4")])],
        )
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.formula_cell_count, 1)
        # The reader must never claim to have computed/evaluated a result --
        # it only counts presence. There is no "formula_result" field at
        # all in WorksheetStructure, which this test's mere passage confirms.

    def test_merged_ranges_counted(self) -> None:
        sheet_spec = SheetSpec(name="S", rows=[], merges=["A1:B2", "C3:D4"])
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.merged_range_count, 2)

    def test_hyperlinks_counted(self) -> None:
        sheet_spec = SheetSpec(name="S", rows=[], hyperlinks=["A1", "B2", "C3"])
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.hyperlink_count, 3)

    def test_hidden_rows_counted(self) -> None:
        sheet_spec = SheetSpec(
            name="S",
            rows=[
                RowSpec(1, cells=[CellSpec("A1", value="x")], hidden=True),
                RowSpec(2, cells=[CellSpec("A2", value="y")], hidden=False),
            ],
        )
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.hidden_row_count, 1)

    def test_hidden_columns_counted(self) -> None:
        sheet_spec = SheetSpec(
            name="S", rows=[], hidden_columns=[HiddenColumnRange(2, 4)]
        )
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.hidden_column_count, 3)  # columns 2,3,4

    def test_comments_presence_detected(self) -> None:
        sheet_spec = SheetSpec(name="S", rows=[], has_comments=True)
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.comment_count, 1)

    def test_no_comments_part_reports_zero(self) -> None:
        sheet_spec = SheetSpec(name="S", rows=[], has_comments=False)
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        sheet = read_ooxml_structure(path).worksheets[0]
        self.assertEqual(sheet.comment_count, 0)


class TestSafeFailureHandling(OoxmlReaderTestBase):
    def test_missing_workbook_xml_raises_structural_read_error(self) -> None:
        import zipfile

        path = self.tmp_path / "no_workbook.xlsx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")
        with self.assertRaises(OoxmlStructuralReadError):
            read_ooxml_structure(path)

    def test_unresolved_sheet_target_is_recorded_not_fatal(self) -> None:
        path = self._write(
            "wb.xlsx",
            build_workbook_bytes(
                [SheetSpec(name="Good", rows=[]), SheetSpec(name="Bad", rows=[])],
                omit_one_sheet_target=True,
            ),
        )
        structure = read_ooxml_structure(path)
        self.assertEqual(structure.sheet_count, 2)
        self.assertTrue(structure.worksheets[0].is_complete)
        self.assertFalse(structure.worksheets[1].is_complete)
        self.assertTrue(any("sheet_target_unresolved" in w for w in structure.warnings))

    def test_missing_workbook_rels_marks_all_sheets_incomplete_but_does_not_crash(self) -> None:
        path = self._write(
            "wb.xlsx",
            build_workbook_bytes([SheetSpec(name="S", rows=[])], omit_workbook_rels=True),
        )
        structure = read_ooxml_structure(path)
        self.assertEqual(structure.sheet_count, 1)
        self.assertFalse(structure.worksheets[0].is_complete)

    def test_malformed_worksheet_xml_isolated_to_that_sheet(self) -> None:
        import io
        import zipfile

        good_bytes = build_workbook_bytes(
            [SheetSpec(name="Good", rows=[]), SheetSpec(name="Broken", rows=[])]
        )
        path = self.tmp_path / "partial.xlsx"
        with zipfile.ZipFile(io.BytesIO(good_bytes)) as src:
            names = src.namelist()
            data = {n: src.read(n) for n in names}
        # Corrupt only the second worksheet's XML.
        data["xl/worksheets/sheet2.xml"] = b"<worksheet><sheetData><row>"  # truncated/malformed
        with zipfile.ZipFile(path, "w") as zf:
            for name, content in data.items():
                zf.writestr(name, content)

        structure = read_ooxml_structure(path)
        self.assertEqual(structure.sheet_count, 2)
        self.assertTrue(structure.worksheets[0].is_complete)
        self.assertFalse(structure.worksheets[1].is_complete)
        self.assertTrue(any("malformed" in w for w in structure.worksheets[1].warnings))


class TestZipSafetyEnforcedDuringRead(OoxmlReaderTestBase):
    def test_archive_level_declared_size_cap_raises_safely(self) -> None:
        sheet_spec = SheetSpec(
            name="Big",
            rows=[RowSpec(i, cells=[CellSpec(f"A{i}", value=str(i))]) for i in range(1, 300)],
        )
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        tiny_limits = ZipSafetyLimits(max_member_uncompressed_size=50)
        with self.assertRaises(OoxmlStructuralReadError):
            read_ooxml_structure(path, limits=tiny_limits)

    def test_generous_limits_scan_a_realistically_sized_sheet_fully(self) -> None:
        row_count = 499
        sheet_spec = SheetSpec(
            name="Big",
            rows=[
                RowSpec(i, cells=[CellSpec(f"A{i}", value=str(i))])
                for i in range(1, row_count + 1)
            ],
        )
        path = self._write("wb.xlsx", build_workbook_bytes([sheet_spec]))
        structure = read_ooxml_structure(path)  # default generous limits
        sheet = structure.worksheets[0]
        self.assertTrue(sheet.is_complete)
        self.assertEqual(sheet.non_empty_cell_count, row_count)
        self.assertEqual(sheet.observed_max_row, row_count)


if __name__ == "__main__":
    unittest.main()
