"""Synthetic OOXML (.xlsx/.xlsm) fixture builder for Prompt 4 tests.

Deliberately hand-builds minimal, valid-enough OOXML ZIP/XML packages
using only the standard library (``zipfile`` + string templates) --
never a real spreadsheet library -- so tests exercise exactly the same
stdlib-only reading path the application itself uses
(``data_compass.infra.format_detection`` /
``data_compass.infra.ooxml_reader``), and so the test suite has zero
third-party dependencies (matching the rest of this project's test
policy -- see ``tests/conftest.py``).

Also provides builders for malformed/adversarial variants (truncated
zip, non-OOXML zip, OLE/CFB signature bytes, delimited text) used to test
the safe-failure paths documented in docs/WORKBOOK_PROFILING.md.

Nothing here is application code; it lives under ``tests/`` and is never
imported by ``data_compass``.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field

_CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="{workbook_content_type}"/>
</Types>"""

_XLSX_WORKBOOK_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
)
_XLSM_WORKBOOK_CONTENT_TYPE = (
    "application/vnd.ms-excel.sheet.macroEnabled.main+xml"
)

_MAIN_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_R_NS = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
_REL_PKG_NS = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
_WORKSHEET_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
)
_COMMENTS_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
)


@dataclass
class CellSpec:
    """One `<c>` cell. ``formula`` implies the cell also gets a `<v>`
    (cached result), matching real producers -- but the reader must
    never evaluate ``formula``, only record its presence."""

    ref: str
    value: str | None = None
    formula: str | None = None
    is_string: bool = True


@dataclass
class RowSpec:
    row_number: int
    cells: list[CellSpec] = field(default_factory=list)
    hidden: bool = False


@dataclass
class HiddenColumnRange:
    min_col: int
    max_col: int


@dataclass
class SheetSpec:
    name: str
    state: str = "visible"  # "visible" | "hidden" | "veryHidden"
    dimension: str | None = None
    rows: list[RowSpec] = field(default_factory=list)
    merges: list[str] = field(default_factory=list)
    hyperlinks: list[str] = field(default_factory=list)  # cell refs
    hidden_columns: list[HiddenColumnRange] = field(default_factory=list)
    has_comments: bool = False


def _render_row(row: RowSpec) -> str:
    hidden_attr = ' hidden="1"' if row.hidden else ""
    cells_xml = []
    for cell in row.cells:
        if cell.formula is not None:
            value_part = f"<f>{cell.formula}</f><v>{cell.value or '0'}</v>"
            cells_xml.append(f'<c r="{cell.ref}">{value_part}</c>')
        elif cell.value is not None:
            type_attr = ' t="str"' if cell.is_string else ""
            cells_xml.append(f'<c r="{cell.ref}"{type_attr}><v>{cell.value}</v></c>')
        else:
            cells_xml.append(f'<c r="{cell.ref}"/>')
    return f'<row r="{row.row_number}"{hidden_attr}>{"".join(cells_xml)}</row>'


def _render_worksheet_xml(sheet: SheetSpec, *, sheet_index: int) -> str:
    dimension_xml = f'<dimension ref="{sheet.dimension}"/>' if sheet.dimension else ""
    cols_xml = ""
    if sheet.hidden_columns:
        col_entries = "".join(
            f'<col min="{c.min_col}" max="{c.max_col}" hidden="1"/>' for c in sheet.hidden_columns
        )
        cols_xml = f"<cols>{col_entries}</cols>"
    rows_xml = "".join(_render_row(r) for r in sheet.rows)
    merges_xml = ""
    if sheet.merges:
        merge_entries = "".join(f'<mergeCell ref="{m}"/>' for m in sheet.merges)
        merges_xml = f'<mergeCells count="{len(sheet.merges)}">{merge_entries}</mergeCells>'
    hyperlinks_xml = ""
    if sheet.hyperlinks:
        link_entries = "".join(
            f'<hyperlink ref="{ref}" r:id="rIdHyperlink{i}"/>'
            for i, ref in enumerate(sheet.hyperlinks)
        )
        hyperlinks_xml = f"<hyperlinks>{link_entries}</hyperlinks>"
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<worksheet {_MAIN_NS} {_R_NS}>"
        f"{dimension_xml}{cols_xml}"
        f"<sheetData>{rows_xml}</sheetData>"
        f"{merges_xml}{hyperlinks_xml}"
        "</worksheet>"
    )


def _render_worksheet_rels(sheet_index: int) -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<Relationships {_REL_PKG_NS}>"
        f'<Relationship Id="rIdComments1" Type="{_COMMENTS_REL_TYPE}" '
        f'Target="../comments{sheet_index + 1}.xml"/>'
        "</Relationships>"
    )


def build_workbook_bytes(
    sheets: list[SheetSpec],
    *,
    macro_enabled: bool = False,
    include_vba_part: bool = False,
    defined_name_count: int = 0,
    external_reference_count: int = 0,
    workbook_protected: bool = False,
    calc_mode: str | None = None,
    date1904: bool = False,
    omit_workbook_rels: bool = False,
    omit_one_sheet_target: bool = False,
) -> bytes:
    """Build a complete, minimal, valid-enough OOXML workbook package as
    raw ZIP bytes. Parameters map directly onto the structural facts
    ``data_compass.infra.ooxml_reader.read_ooxml_structure`` is expected
    to recover -- see docs/WORKBOOK_PROFILING.md for the full field
    list this is designed to exercise."""
    content_type = _XLSM_WORKBOOK_CONTENT_TYPE if macro_enabled else _XLSX_WORKBOOK_CONTENT_TYPE
    content_types_xml = _CONTENT_TYPES_XML.format(workbook_content_type=content_type)

    sheet_entries = []
    for i, sheet in enumerate(sheets):
        state_attr = f' state="{sheet.state}"' if sheet.state != "visible" else ""
        rid = f"rId{i + 1}"
        if omit_one_sheet_target and i == len(sheets) - 1:
            # Sheet references a relationship id that will not exist in
            # the rels file -- exercises the "sheet_target_unresolved"
            # safe-failure path.
            rid = "rIdMissing"
        sheet_entries.append(
            f'<sheet name="{sheet.name}" sheetId="{i + 1}"{state_attr} r:id="{rid}"/>'
        )

    defined_names_xml = ""
    if defined_name_count:
        entries = "".join(
            f'<definedName name="Name{i}">Sheet1!$A$1</definedName>'
            for i in range(defined_name_count)
        )
        defined_names_xml = f"<definedNames>{entries}</definedNames>"

    external_refs_xml = ""
    if external_reference_count:
        entries = "".join(
            f'<externalReference r:id="rIdExt{i}"/>' for i in range(external_reference_count)
        )
        external_refs_xml = f"<externalReferences>{entries}</externalReferences>"

    protection_xml = "<workbookProtection/>" if workbook_protected else ""
    calc_pr_xml = f'<calcPr calcMode="{calc_mode}"/>' if calc_mode else ""
    workbook_pr_xml = f'<workbookPr date1904="{"1" if date1904 else "0"}"/>'

    workbook_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<workbook {_MAIN_NS} {_R_NS}>"
        f"{workbook_pr_xml}"
        f'<sheets>{"".join(sheet_entries)}</sheets>'
        f"{defined_names_xml}{external_refs_xml}{protection_xml}{calc_pr_xml}"
        "</workbook>"
    )

    rel_entries = []
    for i, _sheet in enumerate(sheets):
        rel_entries.append(
            f'<Relationship Id="rId{i + 1}" Type="{_WORKSHEET_REL_TYPE}" '
            f'Target="worksheets/sheet{i + 1}.xml"/>'
        )
    workbook_rels_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<Relationships {_REL_PKG_NS}>{''.join(rel_entries)}</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        if not omit_workbook_rels:
            zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        if include_vba_part:
            zf.writestr("xl/vbaProject.bin", b"fake-vba-bytes")
        for i, sheet in enumerate(sheets):
            sheet_xml = _render_worksheet_xml(sheet, sheet_index=i)
            zf.writestr(f"xl/worksheets/sheet{i + 1}.xml", sheet_xml)
            if sheet.has_comments:
                zf.writestr(
                    f"xl/worksheets/_rels/sheet{i + 1}.xml.rels", _render_worksheet_rels(i)
                )
                zf.writestr(f"xl/comments{i + 1}.xml", "<comments/>")
    return buf.getvalue()


def build_arbitrary_zip_bytes() -> bytes:
    """A structurally valid ZIP with none of the required OOXML parts --
    exercises ``DetectedFormat.ZIP_NOT_OOXML``."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "not a workbook")
    return buf.getvalue()


def build_truncated_zip_bytes(valid_zip_bytes: bytes, *, keep_bytes: int = 40) -> bytes:
    """Truncate otherwise-valid zip bytes, keeping the leading local-file
    signature but dropping the central directory -- exercises
    ``DetectedFormat.INVALID_ZIP``. ``keep_bytes`` must be small enough to
    drop the central directory but large enough to keep the ``PK\\x03\\x04``
    signature (4 bytes)."""
    truncated = valid_zip_bytes[:keep_bytes]
    assert truncated.startswith(b"PK\x03\x04"), "truncation dropped the ZIP signature itself"
    return truncated


#: OLE/Compound File Binary signature -- legacy `.xls` and the container
#: shape MS-OFFCRYPTO uses for encrypted OOXML packages.
OLE_CFB_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def build_ole_signature_bytes(*, filler: bytes = b"\x00", length: int = 64) -> bytes:
    """Bytes with a genuine OLE/CFB header signature followed by filler
    -- exercises ``DetectedFormat.LEGACY_XLS`` (paired with a ``.xls``
    declared extension) or ``DetectedFormat.POSSIBLY_ENCRYPTED`` (paired
    with a ``.xlsx``/``.xlsm`` declared extension). Not a real OLE
    document -- Data Compass never attempts to parse this format's
    internals; only the signature is exercised."""
    return OLE_CFB_SIGNATURE + filler * length


def build_csv_bytes() -> bytes:
    return b"company,country,revenue\nAcme,US,1000\nGlobex,UK,2000\n"


def build_zip_bomb_like_bytes(*, member_count: int = 5000) -> bytes:
    """A ZIP with an excessive member count -- exercises
    ``check_archive_safety``'s member-count limit (see
    ``data_compass.infra.zip_safety``). Each member is tiny; this tests
    the *count* limit specifically, not the size/ratio limits (those are
    covered directly in ``zip_safety`` tests with hand-crafted
    ``ZipSafetyLimits``)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(member_count):
            zf.writestr(f"member_{i}.txt", "x")
    return buf.getvalue()


__all__ = [
    "CellSpec",
    "RowSpec",
    "HiddenColumnRange",
    "SheetSpec",
    "build_workbook_bytes",
    "build_arbitrary_zip_bytes",
    "build_truncated_zip_bytes",
    "build_ole_signature_bytes",
    "build_csv_bytes",
    "build_zip_bomb_like_bytes",
    "OLE_CFB_SIGNATURE",
]
