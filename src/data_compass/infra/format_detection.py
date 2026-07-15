"""Physical file-format identification, independent of filename extension.

Infrastructure concern: touches the filesystem (reads a small header,
and for ZIP-shaped files, its central directory and a couple of small
named members) but makes no business-meaning decisions. See
docs/WORKBOOK_PROFILING.md "Format identification" for the full
write-up and the threat model.

Extension is a *hint*, never proof of physical validity (Prompt 4
objective section 4.5 / 26): a ``.xlsx`` file that isn't a ZIP at all,
an arbitrary ZIP renamed ``.xlsx``, a CSV renamed ``.xlsx``, and a
corrupted ZIP container must all be truthfully distinguished from an
actual plausible OOXML workbook package.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from data_compass.domain.profile import DetectedFormat
from data_compass.exceptions import DataCompassError
from data_compass.infra.zip_safety import (
    DEFAULT_ZIP_SAFETY_LIMITS,
    ZipSafetyError,
    ZipSafetyLimits,
    check_archive_safety,
)

#: Local file header signature for a non-empty ZIP archive.
_ZIP_LOCAL_FILE_SIGNATURE = b"PK\x03\x04"
#: End-of-central-directory signature for a genuinely empty ZIP archive.
_ZIP_EMPTY_ARCHIVE_SIGNATURE = b"PK\x05\x06"
#: OLE/Compound File Binary signature -- legacy ``.xls``, and also the
#: container shape MS-OFFCRYPTO uses to wrap an encrypted OOXML package.
_OLE_CFB_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

_CONTENT_TYPES_PART = "[Content_Types].xml"
_WORKBOOK_PART = "xl/workbook.xml"
_VBA_PROJECT_PART = "xl/vbaProject.bin"

#: Required OOXML parts for a plausible workbook package (see
#: docs/WORKBOOK_PROFILING.md -- a ZIP signature alone is not proof).
_REQUIRED_OOXML_PARTS = (_CONTENT_TYPES_PART, _WORKBOOK_PART)

_CONTENT_TYPES_NS = {"ct": "http://schemas.openxmlformats.org/package/2006/content-types"}
_MACRO_WORKBOOK_CONTENT_TYPE = (
    "application/vnd.ms-excel.sheet.macroEnabled.main+xml"
)

#: Extensions truthfully expected for each detected format. Used only to
#: compute ``extension_format_agree`` -- never to *decide* the detected
#: format in the first place.
EXPECTED_EXTENSIONS: dict[DetectedFormat, frozenset[str]] = {
    DetectedFormat.OOXML_XLSX: frozenset({".xlsx"}),
    DetectedFormat.OOXML_XLSM: frozenset({".xlsm"}),
    DetectedFormat.LEGACY_XLS: frozenset({".xls"}),
    DetectedFormat.DELIMITED_TEXT: frozenset({".csv"}),
}

#: Reader backend identifier for formats this codebase can structurally
#: parse. ``None`` for anything without a safe reader.
_READER_BACKEND_BY_FORMAT: dict[DetectedFormat, str] = {
    DetectedFormat.OOXML_XLSX: "stdlib_ooxml_v1",
    DetectedFormat.OOXML_XLSM: "stdlib_ooxml_v1",
}

#: Formats this codebase can structurally profile in Prompt 4.
SUPPORTED_FORMATS: frozenset[DetectedFormat] = frozenset(_READER_BACKEND_BY_FORMAT)


class FormatDetectionError(DataCompassError):
    """Raised only for an I/O failure while reading the file header
    itself (e.g. permission denied, file vanished) -- never for the file
    simply being an unsupported or malformed format, which is a normal,
    truthfully-reported detection *result*, not an exception."""


@dataclass(frozen=True)
class FormatDetectionResult:
    """The outcome of physical format identification for one file."""

    declared_extension: str
    detected_format: DetectedFormat
    extension_format_agree: bool
    supported_for_profiling: bool
    reader_backend: str | None
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _looks_like_text(path: Path, *, sample_size: int = 8192) -> bool:
    """Conservative delimited-text heuristic: no NUL bytes and the
    sample decodes as UTF-8 (or falls back to Latin-1 without control
    characters). Not a CSV parser -- just a plausibility check."""
    try:
        with path.open("rb") as fh:
            sample = fh.read(sample_size)
    except OSError:
        return False
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
        return True
    except UnicodeDecodeError:
        pass
    # Latin-1 never fails to decode; instead check for control characters
    # (excluding common whitespace) as a proxy for "not actually text".
    text = sample.decode("latin-1")
    control_chars = sum(1 for ch in text if ord(ch) < 32 and ch not in "\r\n\t")
    return control_chars == 0


def _identify_zip_container(
    path: Path, *, limits: ZipSafetyLimits
) -> tuple[DetectedFormat, list[str]]:
    warnings: list[str] = []
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return DetectedFormat.INVALID_ZIP, warnings

    with zf:
        try:
            check_archive_safety(zf, limits)
        except ZipSafetyError as exc:
            warnings.append(f"zip_safety_limit_exceeded: {exc.message}")
            return DetectedFormat.INVALID_ZIP, warnings

        namelist = set(zf.namelist())
        if not all(part in namelist for part in _REQUIRED_OOXML_PARTS):
            return DetectedFormat.ZIP_NOT_OOXML, warnings

        has_vba = _VBA_PROJECT_PART in namelist

        try:
            content_types_xml = zf.read(_CONTENT_TYPES_PART)
        except (KeyError, zipfile.BadZipFile, OSError) as exc:
            warnings.append(f"content_types_read_failed: {exc}")
            return (DetectedFormat.OOXML_XLSM if has_vba else DetectedFormat.OOXML_XLSX), warnings

        is_macro_enabled = has_vba
        try:
            root = ET.fromstring(content_types_xml)
            for override in root.findall("ct:Override", _CONTENT_TYPES_NS):
                part_name = override.get("PartName", "")
                if part_name.lstrip("/") == _WORKBOOK_PART:
                    content_type = override.get("ContentType", "")
                    if "macroEnabled" in content_type:
                        is_macro_enabled = True
                    break
        except ET.ParseError as exc:
            warnings.append(f"content_types_malformed_xml: {exc}")

        return (
            DetectedFormat.OOXML_XLSM if is_macro_enabled else DetectedFormat.OOXML_XLSX
        ), warnings


def identify_format(
    path: Path,
    *,
    declared_extension: str,
    limits: ZipSafetyLimits = DEFAULT_ZIP_SAFETY_LIMITS,
) -> FormatDetectionResult:
    """Identify the physical format of ``path``, independent of
    ``declared_extension`` (normally the source observation's recorded
    extension). Never raises for a malformed/unsupported file -- only
    for an I/O failure reading the header itself."""
    ext = declared_extension.lower()
    if not ext.startswith("."):
        ext = f".{ext}" if ext else ext

    try:
        with path.open("rb") as fh:
            header = fh.read(8)
    except OSError as exc:
        raise FormatDetectionError(
            f"Could not read file header for format detection: {path}",
            details={"path": str(path), "error": str(exc)},
        ) from exc

    warnings: list[str] = []
    if header.startswith(_ZIP_LOCAL_FILE_SIGNATURE) or header.startswith(
        _ZIP_EMPTY_ARCHIVE_SIGNATURE
    ):
        detected, zip_warnings = _identify_zip_container(path, limits=limits)
        warnings.extend(zip_warnings)
    elif header.startswith(_OLE_CFB_SIGNATURE):
        # See DetectedFormat.POSSIBLY_ENCRYPTED docstring: this is a
        # documented heuristic (container shape), not forensic proof.
        detected = (
            DetectedFormat.POSSIBLY_ENCRYPTED
            if ext in (".xlsx", ".xlsm")
            else DetectedFormat.LEGACY_XLS
        )
    elif ext == ".csv" and _looks_like_text(path):
        detected = DetectedFormat.DELIMITED_TEXT
    else:
        detected = DetectedFormat.UNKNOWN

    expected = EXPECTED_EXTENSIONS.get(detected)
    if expected is not None:
        agree = ext in expected
        if not agree:
            warnings.append(
                f"extension_format_mismatch: extension={ext!r} detected={detected.value!r}"
            )
    else:
        # INVALID_ZIP / ZIP_NOT_OOXML / POSSIBLY_ENCRYPTED / UNKNOWN have no
        # single "correct" extension to compare against -- agreement is
        # not a meaningful concept for them, so it is reported as False
        # without an extra redundant mismatch warning (the detected
        # format itself already communicates the anomaly).
        agree = False

    return FormatDetectionResult(
        declared_extension=ext,
        detected_format=detected,
        extension_format_agree=agree,
        supported_for_profiling=detected in SUPPORTED_FORMATS,
        reader_backend=_READER_BACKEND_BY_FORMAT.get(detected),
        warnings=tuple(warnings),
    )


__all__ = [
    "FormatDetectionError",
    "FormatDetectionResult",
    "EXPECTED_EXTENSIONS",
    "SUPPORTED_FORMATS",
    "identify_format",
]
