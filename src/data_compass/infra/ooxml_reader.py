"""OOXML (.xlsx/.xlsm) structural reader.

Infra concern: parses a ZIP/XML container to describe its *shape* --
sheet names/order/visibility, reported vs. observed dimensions,
cell/formula/merge/hyperlink counts, hidden rows/columns -- never
business meaning and never full cell values (see module docstring of
``data_compass.domain.profile`` "Core principle"). See
docs/WORKBOOK_PROFILING.md "OOXML structural reader" for the full
write-up.

Deliberately stdlib-only (``zipfile`` + ``xml.etree.ElementTree``), not
openpyxl, to preserve the zero-runtime-dependency portability guarantee
(docs/DECISIONS.md D2/D3/D5, D16). Macros, formulas, external links, and
hyperlinks are never executed, evaluated, or followed -- only their
*presence* is ever recorded.

Returns plain, framework-free result objects (:class:`WorkbookStructure`
/ :class:`WorksheetStructure`), not the persisted
``data_compass.domain.profile`` dataclasses -- the service layer
(``data_compass.services.workbook_profiling_service``) decides identity
and persistence, mirroring the infra/service split already established
by ``data_compass.infra.discovery`` and ``data_compass.infra.fingerprint``
in Prompt 3.

Bounded memory: worksheet XML is parsed with
``xml.etree.ElementTree.iterparse`` over a :class:`BoundedReader`-wrapped
stream, clearing each ``<row>`` element (and its now-processed ``<c>``
children) as soon as it has been scanned, so memory use does not grow
with worksheet size.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from data_compass.domain.profile import SheetVisibility
from data_compass.exceptions import DataCompassError
from data_compass.infra.zip_safety import (
    DEFAULT_ZIP_SAFETY_LIMITS,
    BoundedReader,
    ZipSafetyError,
    ZipSafetyLimits,
    check_archive_safety,
)

_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_WORKBOOK_PART = "xl/workbook.xml"
_WORKBOOK_RELS_PART = "xl/_rels/workbook.xml.rels"
_VBA_PROJECT_PART = "xl/vbaProject.bin"

#: Elements cleared as soon as their own "end" event has been fully
#: handled, to bound memory regardless of worksheet size (see module
#: docstring "Bounded memory").
_CLEAR_ON_END = frozenset(
    {
        "dimension",
        "c",
        "row",
        "col",
        "mergeCell",
        "hyperlink",
        "sheetData",
        "cols",
        "mergeCells",
        "hyperlinks",
        "worksheet",
    }
)


class OoxmlStructuralReadError(DataCompassError):
    """Raised when the workbook cannot be safely opened/parsed at all:
    missing required part, malformed XML in a required part, or a
    zip-safety violation actually encountered while reading. Callers
    (the service layer) should record this as a FAILED profile, never
    let it propagate as an uncaught crash of the calling run."""


def _local(tag: str) -> str:
    """Strip an ElementTree namespace prefix: ``'{ns}tag' -> 'tag'``."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _r_id(elem: ET.Element) -> str | None:
    return elem.get(f"{{{_REL_NS}}}id")


def _col_letters_to_index(letters: str) -> int:
    """``'A' -> 1``, ``'Z' -> 26``, ``'AA' -> 27``, ..."""
    result = 0
    for ch in letters:
        result = result * 26 + (ord(ch.upper()) - ord("A") + 1)
    return result


def _split_cell_ref(ref: str) -> tuple[int, int] | None:
    """``'A1' -> (1, 1)`` as ``(row, col)``. ``None`` if unparseable."""
    letters = ""
    digits = ""
    for ch in ref:
        if ch.isalpha():
            letters += ch
        elif ch.isdigit():
            digits += ch
        else:
            return None
    if not letters or not digits:
        return None
    try:
        row = int(digits)
    except ValueError:
        return None
    return row, _col_letters_to_index(letters)


def _parse_dimension_ref(ref: str) -> tuple[int, int, int, int] | None:
    """``'A1:C10' -> (min_row, min_col, max_row, max_col)``. A
    single-cell dimension (``'A1'``) returns the same cell for both
    corners. ``None`` if the ref is empty/unparseable -- some malformed
    or hand-edited workbooks omit or corrupt this attribute; the
    reported dimension is then simply unavailable, never a hard failure
    (see docs/WORKBOOK_PROFILING.md "Reported vs. observed dimensions")."""
    if not ref:
        return None
    parts = ref.split(":")
    first = _split_cell_ref(parts[0])
    if first is None:
        return None
    if len(parts) == 1:
        return first[0], first[1], first[0], first[1]
    second = _split_cell_ref(parts[1])
    if second is None:
        return first[0], first[1], first[0], first[1]
    return (
        min(first[0], second[0]),
        min(first[1], second[1]),
        max(first[0], second[0]),
        max(first[1], second[1]),
    )


@dataclass(frozen=True)
class WorksheetStructure:
    """Plain-data structural scan result for one worksheet part."""

    sheet_index: int
    sheet_name: str
    visibility: SheetVisibility
    internal_sheet_ref: str
    reported_dimension: str | None
    reported_max_row: int | None
    reported_max_column: int | None
    observed_max_row: int | None
    observed_max_column: int | None
    non_empty_cell_count: int
    populated_row_count: int
    merged_range_count: int
    formula_cell_count: int
    hyperlink_count: int
    comment_count: int | None
    hidden_row_count: int
    hidden_column_count: int
    is_empty: bool
    is_complete: bool
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class WorkbookStructure:
    """Plain-data structural scan result for an entire workbook."""

    sheet_count: int
    visible_sheet_count: int
    hidden_sheet_count: int
    very_hidden_sheet_count: int
    defined_name_count: int
    external_link_count: int
    has_macros: bool
    workbook_protected: bool
    calc_mode: str | None
    date_system: str
    worksheets: tuple[WorksheetStructure, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _read_workbook_xml(zf: zipfile.ZipFile) -> ET.Element:
    try:
        data = zf.read(_WORKBOOK_PART)
    except KeyError as exc:
        raise OoxmlStructuralReadError(
            f"Required part {_WORKBOOK_PART!r} is missing.",
            details={"part": _WORKBOOK_PART},
        ) from exc
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise OoxmlStructuralReadError(
            f"Required part {_WORKBOOK_PART!r} is not well-formed XML.",
            details={"part": _WORKBOOK_PART, "error": str(exc)},
        ) from exc


def _read_workbook_rels(zf: zipfile.ZipFile) -> dict[str, str]:
    """Map relationship id -> target part path (e.g.
    ``'rId1' -> 'xl/worksheets/sheet1.xml'``). Returns an empty mapping,
    never raises, if the rels part is missing/malformed -- callers treat
    a sheet whose target cannot be resolved as a recorded warning, not a
    hard failure, since some producers write unusual package layouts."""
    try:
        data = zf.read(_WORKBOOK_RELS_PART)
    except KeyError:
        return {}
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return {}
    mapping: dict[str, str] = {}
    for rel in root:
        if _local(rel.tag) != "Relationship":
            continue
        rid = rel.get("Id")
        target = rel.get("Target")
        if not rid or not target:
            continue
        # Targets are conventionally relative to 'xl/', e.g. "worksheets/sheet1.xml".
        resolved = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        mapping[rid] = resolved
    return mapping


def _worksheet_rels_part(worksheet_part: str) -> str:
    """``'xl/worksheets/sheet1.xml' -> 'xl/worksheets/_rels/sheet1.xml.rels'``"""
    prefix, _, name = worksheet_part.rpartition("/")
    return f"{prefix}/_rels/{name}.rels"


def _has_comments_part(zf: zipfile.ZipFile, worksheet_part: str, namelist: set[str]) -> bool:
    """Best-effort: a worksheet has comments if its own relationships
    file references a part whose relationship Type ends in
    ``'/comments'``. Never treated as authoritative content inspection --
    only presence is recorded, never comment text."""
    rels_part = _worksheet_rels_part(worksheet_part)
    if rels_part not in namelist:
        return False
    try:
        root = ET.fromstring(zf.read(rels_part))
    except (KeyError, ET.ParseError):
        return False
    for rel in root:
        if _local(rel.tag) != "Relationship":
            continue
        if rel.get("Type", "").endswith("/comments"):
            return True
    return False


def _empty_worksheet_structure(
    *,
    sheet_index: int,
    sheet_name: str,
    visibility: SheetVisibility,
    internal_sheet_ref: str,
    warning: str,
) -> WorksheetStructure:
    """A placeholder result for a sheet whose part could not be read at
    all -- truthfully marked incomplete rather than silently omitted
    (see docs/DATA_INVARIANTS.md #2)."""
    return WorksheetStructure(
        sheet_index=sheet_index,
        sheet_name=sheet_name,
        visibility=visibility,
        internal_sheet_ref=internal_sheet_ref,
        reported_dimension=None,
        reported_max_row=None,
        reported_max_column=None,
        observed_max_row=None,
        observed_max_column=None,
        non_empty_cell_count=0,
        populated_row_count=0,
        merged_range_count=0,
        formula_cell_count=0,
        hyperlink_count=0,
        comment_count=None,
        hidden_row_count=0,
        hidden_column_count=0,
        is_empty=True,
        is_complete=False,
        warnings=(warning,),
    )


def _scan_worksheet(
    zf: zipfile.ZipFile,
    *,
    worksheet_part: str,
    sheet_index: int,
    sheet_name: str,
    visibility: SheetVisibility,
    limits: ZipSafetyLimits,
) -> WorksheetStructure:
    warnings: list[str] = []
    reported_dimension: str | None = None
    reported_max_row: int | None = None
    reported_max_column: int | None = None
    observed_max_row: int | None = None
    observed_max_column: int | None = None
    non_empty_cell_count = 0
    populated_row_count = 0
    merged_range_count = 0
    formula_cell_count = 0
    hyperlink_count = 0
    hidden_row_count = 0
    hidden_column_count = 0
    is_complete = True
    current_row_has_data = False

    try:
        raw_stream = zf.open(worksheet_part)
    except KeyError as exc:
        raise OoxmlStructuralReadError(
            f"Referenced worksheet part {worksheet_part!r} is missing.",
            details={"part": worksheet_part},
        ) from exc

    bounded = BoundedReader(
        raw_stream, max_bytes=limits.max_member_uncompressed_size, member_name=worksheet_part
    )
    try:
        try:
            for event, elem in ET.iterparse(bounded, events=("start", "end")):
                tag = _local(elem.tag)
                if event == "start":
                    if tag == "row":
                        current_row_has_data = False
                    continue

                # event == "end"
                if tag == "dimension":
                    ref = elem.get("ref")
                    reported_dimension = ref
                    parsed = _parse_dimension_ref(ref) if ref else None
                    if parsed is not None:
                        _, _, reported_max_row, reported_max_column = parsed
                elif tag == "c":
                    cell_ref = elem.get("r")
                    has_v = any(_local(child.tag) == "v" for child in elem)
                    has_is = any(_local(child.tag) == "is" for child in elem)
                    has_f = any(_local(child.tag) == "f" for child in elem)
                    if has_f:
                        formula_cell_count += 1
                    if has_v or has_is or has_f:
                        non_empty_cell_count += 1
                        current_row_has_data = True
                        if cell_ref:
                            pos = _split_cell_ref(cell_ref)
                            if pos is not None:
                                row, col = pos
                                observed_max_row = (
                                    row if observed_max_row is None else max(observed_max_row, row)
                                )
                                observed_max_column = (
                                    col
                                    if observed_max_column is None
                                    else max(observed_max_column, col)
                                )
                elif tag == "row":
                    # Deliberately does NOT update observed_max_row from
                    # this row's own declared "r" attribute: an empty
                    # <row r="N"/> element (no populated cells) must not
                    # inflate the *observed* bound -- observed bounds
                    # come only from actual non-empty cells encountered
                    # (see the "c" branch above), keeping "observed"
                    # truthfully distinct from "reported"
                    # (docs/WORKBOOK_PROFILING.md "Reported vs. observed
                    # dimensions").
                    if current_row_has_data:
                        populated_row_count += 1
                    if elem.get("hidden") in ("1", "true"):
                        hidden_row_count += 1
                elif tag == "col":
                    if elem.get("hidden") in ("1", "true"):
                        try:
                            col_min = int(elem.get("min", "0"))
                            col_max = int(elem.get("max", "0"))
                            if col_max >= col_min > 0:
                                hidden_column_count += col_max - col_min + 1
                        except ValueError:
                            pass
                elif tag == "mergeCell":
                    merged_range_count += 1
                elif tag == "hyperlink":
                    hyperlink_count += 1

                if tag in _CLEAR_ON_END:
                    elem.clear()
        except ET.ParseError as exc:
            warnings.append(f"worksheet_xml_malformed: {exc}")
            is_complete = False
        except ZipSafetyError as exc:
            warnings.append(f"zip_safety_limit_exceeded: {exc.message}")
            is_complete = False
    finally:
        bounded.close()

    comment_count: int | None
    try:
        comment_count = 1 if _has_comments_part(zf, worksheet_part, set(zf.namelist())) else 0
    except Exception:  # noqa: BLE001 - comment detection is best-effort, never fatal.
        comment_count = None

    return WorksheetStructure(
        sheet_index=sheet_index,
        sheet_name=sheet_name,
        visibility=visibility,
        internal_sheet_ref=worksheet_part,
        reported_dimension=reported_dimension,
        reported_max_row=reported_max_row,
        reported_max_column=reported_max_column,
        observed_max_row=observed_max_row,
        observed_max_column=observed_max_column,
        non_empty_cell_count=non_empty_cell_count,
        populated_row_count=populated_row_count,
        merged_range_count=merged_range_count,
        formula_cell_count=formula_cell_count,
        hyperlink_count=hyperlink_count,
        comment_count=comment_count,
        hidden_row_count=hidden_row_count,
        hidden_column_count=hidden_column_count,
        is_empty=(non_empty_cell_count == 0),
        is_complete=is_complete,
        warnings=tuple(warnings),
    )


def read_ooxml_structure(
    path: Path, *, limits: ZipSafetyLimits = DEFAULT_ZIP_SAFETY_LIMITS
) -> WorkbookStructure:
    """Structurally scan a verified OOXML (``.xlsx``/``.xlsm``) file.

    Callers must have already confirmed (via
    ``data_compass.infra.format_detection.identify_format``) that this
    file is ``OOXML_XLSX``/``OOXML_XLSM`` -- this function independently
    re-validates archive safety (never trusts a prior check alone) but
    assumes the caller has already ruled out non-OOXML formats.

    Never executes macros, evaluates formulas, or follows external
    links/hyperlinks -- only records their *presence* and counts. Raises
    :class:`OoxmlStructuralReadError` if the package cannot be safely
    opened or its required parts are missing/malformed; per-worksheet
    failures are instead captured as an incomplete
    :class:`WorksheetStructure` with a warning, so one bad sheet does not
    abort profiling of the rest of the workbook (docs/DATA_INVARIANTS.md
    #2 -- no source record may simply vanish without a trace).
    """
    warnings: list[str] = []
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise OoxmlStructuralReadError(
            f"Could not open {path} as a ZIP archive.",
            details={"path": str(path), "error": str(exc)},
        ) from exc

    with zf:
        try:
            check_archive_safety(zf, limits)
        except ZipSafetyError as exc:
            raise OoxmlStructuralReadError(
                f"Archive safety check failed for {path}: {exc.message}",
                details={"path": str(path)},
            ) from exc

        workbook_root = _read_workbook_xml(zf)
        rels = _read_workbook_rels(zf)
        namelist = set(zf.namelist())

        has_macros = _VBA_PROJECT_PART in namelist
        workbook_protected = False
        calc_mode: str | None = None
        date_system = "1900"
        defined_name_count = 0
        external_link_count = 0
        sheet_entries: list[tuple[str | None, str, SheetVisibility]] = []

        for child in workbook_root:
            local = _local(child.tag)
            if local == "sheets":
                for sheet in child:
                    if _local(sheet.tag) != "sheet":
                        continue
                    name = sheet.get("name", "")
                    state = sheet.get("state", "visible")
                    if state == "hidden":
                        visibility = SheetVisibility.HIDDEN
                    elif state == "veryHidden":
                        visibility = SheetVisibility.VERY_HIDDEN
                    else:
                        visibility = SheetVisibility.VISIBLE
                    sheet_entries.append((_r_id(sheet), name, visibility))
            elif local == "definedNames":
                defined_name_count = sum(1 for c in child if _local(c.tag) == "definedName")
            elif local == "externalReferences":
                external_link_count = sum(
                    1 for c in child if _local(c.tag) == "externalReference"
                )
            elif local == "workbookProtection":
                workbook_protected = True
            elif local == "calcPr":
                calc_mode = child.get("calcMode")
            elif local == "workbookPr":
                date_system = "1904" if child.get("date1904") in ("1", "true") else "1900"

        worksheets: list[WorksheetStructure] = []
        for index, (rid, name, visibility) in enumerate(sheet_entries):
            if rid is None:
                warnings.append(f"sheet_missing_relationship_id: name={name!r}")
                worksheets.append(
                    _empty_worksheet_structure(
                        sheet_index=index,
                        sheet_name=name,
                        visibility=visibility,
                        internal_sheet_ref="",
                        warning="sheet_missing_relationship_id",
                    )
                )
                continue

            worksheet_part = rels.get(rid)
            if worksheet_part is None or worksheet_part not in namelist:
                warnings.append(
                    f"sheet_target_unresolved: name={name!r} relationship_id={rid!r}"
                )
                worksheets.append(
                    _empty_worksheet_structure(
                        sheet_index=index,
                        sheet_name=name,
                        visibility=visibility,
                        internal_sheet_ref=worksheet_part or "",
                        warning="sheet_target_unresolved",
                    )
                )
                continue

            try:
                worksheets.append(
                    _scan_worksheet(
                        zf,
                        worksheet_part=worksheet_part,
                        sheet_index=index,
                        sheet_name=name,
                        visibility=visibility,
                        limits=limits,
                    )
                )
            except OoxmlStructuralReadError as exc:
                warnings.append(f"worksheet_read_failed: sheet={name!r}: {exc.message}")
                worksheets.append(
                    _empty_worksheet_structure(
                        sheet_index=index,
                        sheet_name=name,
                        visibility=visibility,
                        internal_sheet_ref=worksheet_part,
                        warning=f"worksheet_read_failed: {exc.message}",
                    )
                )

        return WorkbookStructure(
            sheet_count=len(worksheets),
            visible_sheet_count=sum(
                1 for w in worksheets if w.visibility == SheetVisibility.VISIBLE
            ),
            hidden_sheet_count=sum(
                1 for w in worksheets if w.visibility == SheetVisibility.HIDDEN
            ),
            very_hidden_sheet_count=sum(
                1 for w in worksheets if w.visibility == SheetVisibility.VERY_HIDDEN
            ),
            defined_name_count=defined_name_count,
            external_link_count=external_link_count,
            has_macros=has_macros,
            workbook_protected=workbook_protected,
            calc_mode=calc_mode,
            date_system=date_system,
            worksheets=tuple(worksheets),
            warnings=tuple(warnings),
        )


__all__ = [
    "OoxmlStructuralReadError",
    "WorksheetStructure",
    "WorkbookStructure",
    "read_ooxml_structure",
]
