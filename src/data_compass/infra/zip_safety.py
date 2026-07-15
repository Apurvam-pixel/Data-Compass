"""ZIP-bomb / resource-exhaustion safeguards for OOXML inspection.

OOXML workbooks (``.xlsx``/``.xlsm``) are ZIP containers. A hostile or
corrupted package could declare a small compressed size while
decompressing to an enormous amount of data ("zip bomb"), or contain an
excessive number of members, to exhaust memory or CPU during profiling.
This module implements two independent, complementary layers of defense
(see docs/WORKBOOK_PROFILING.md "Security requirements" and "ZIP-bomb
and resource-exhaustion discipline"):

1. **Declared-size pre-check** (:func:`check_archive_safety`): reading a
   ZIP's central directory (``ZipFile.infolist()``) never decompresses
   anything, so member count, per-member declared uncompressed size,
   total declared uncompressed size, and declared compression ratio can
   all be checked cheaply *before* any member is read. This rejects the
   overwhelming majority of pathological packages for free.
2. **Bounded-read wrapper** (:class:`BoundedReader`): because a
   sufficiently adversarial DEFLATE stream can decompress to more bytes
   than its own central-directory header declares, streaming reads of
   worksheet XML are wrapped so that exceeding the per-member byte cap
   *while actually reading* raises immediately, regardless of what the
   archive claimed it would contain.

Defaults are configurable (not hard-coded tiny values that would reject
legitimate large workbooks) -- see :class:`ZipSafetyLimits`. This is a
practical mitigation, not a claim of perfect zip-bomb immunity; see
docs/WORKBOOK_PROFILING.md "Known limitations".
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from typing import IO

from data_compass.exceptions import DataCompassError


class ZipSafetyError(DataCompassError):
    """Raised when an archive (or a read from one of its members)
    exceeds a configured safety limit. Callers should treat this as an
    integrity/safety problem, not an isolated parsing quirk -- see
    ``WorkbookProfilingService``'s failure policy."""


@dataclass(frozen=True)
class ZipSafetyLimits:
    """Configurable ZIP safety thresholds. Defaults are generous enough
    for legitimate large workbooks while still rejecting obviously
    pathological packages; callers (tests, or a future settings surface)
    may override any of them."""

    max_member_count: int = 2_000
    max_member_uncompressed_size: int = 200 * 1024 * 1024  # 200 MiB
    max_total_uncompressed_size: int = 500 * 1024 * 1024  # 500 MiB
    max_compression_ratio: float = 100.0
    """Rejects a member if declared_uncompressed / declared_compressed
    exceeds this. Ordinary XML compresses well (ratios of 5-20x are
    common); a ratio far beyond that on a single member is a classic
    zip-bomb signature."""


DEFAULT_ZIP_SAFETY_LIMITS = ZipSafetyLimits()


def check_archive_safety(
    zf: zipfile.ZipFile, limits: ZipSafetyLimits = DEFAULT_ZIP_SAFETY_LIMITS
) -> None:
    """Validate declared member/archive sizes from the central directory
    only -- never decompresses anything. Raises :class:`ZipSafetyError`
    on the first violation found."""
    infos = zf.infolist()
    if len(infos) > limits.max_member_count:
        raise ZipSafetyError(
            f"Archive has {len(infos)} members, exceeding the configured "
            f"limit of {limits.max_member_count}.",
            details={"member_count": len(infos), "limit": limits.max_member_count},
        )

    total_declared = 0
    for info in infos:
        if info.file_size > limits.max_member_uncompressed_size:
            raise ZipSafetyError(
                f"Archive member {info.filename!r} declares an uncompressed size "
                f"of {info.file_size} bytes, exceeding the configured limit of "
                f"{limits.max_member_uncompressed_size} bytes.",
                details={
                    "member": info.filename,
                    "declared_size": info.file_size,
                    "limit": limits.max_member_uncompressed_size,
                },
            )
        if info.compress_size > 0:
            ratio = info.file_size / info.compress_size
            if ratio > limits.max_compression_ratio:
                raise ZipSafetyError(
                    f"Archive member {info.filename!r} has a declared compression "
                    f"ratio of {ratio:.1f}x, exceeding the configured limit of "
                    f"{limits.max_compression_ratio}x.",
                    details={
                        "member": info.filename,
                        "ratio": ratio,
                        "limit": limits.max_compression_ratio,
                    },
                )
        total_declared += info.file_size
        if total_declared > limits.max_total_uncompressed_size:
            raise ZipSafetyError(
                f"Archive's total declared uncompressed size exceeds the "
                f"configured limit of {limits.max_total_uncompressed_size} bytes.",
                details={
                    "total_declared_size": total_declared,
                    "limit": limits.max_total_uncompressed_size,
                },
            )


class BoundedReader:
    """A read-only wrapper around a file-like object that raises
    :class:`ZipSafetyError` if more than ``max_bytes`` are ever actually
    read from it -- a defense against a compressed stream that
    decompresses to more data than its own central-directory header
    declared. Only implements the small subset of the file protocol
    ``xml.etree.ElementTree.iterparse`` needs (``read``)."""

    def __init__(self, stream: IO[bytes], *, max_bytes: int, member_name: str = "") -> None:
        self._stream = stream
        self._max_bytes = max_bytes
        self._member_name = member_name
        self._read_so_far = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        self._read_so_far += len(chunk)
        if self._read_so_far > self._max_bytes:
            raise ZipSafetyError(
                f"Reading archive member {self._member_name!r} exceeded the "
                f"configured per-member byte limit of {self._max_bytes} bytes "
                "during actual decompression (declared size may have "
                "understated the true decompressed size).",
                details={"member": self._member_name, "limit": self._max_bytes},
            )
        return chunk

    def close(self) -> None:
        self._stream.close()

    def __enter__(self) -> "BoundedReader":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


__all__ = [
    "ZipSafetyError",
    "ZipSafetyLimits",
    "DEFAULT_ZIP_SAFETY_LIMITS",
    "check_archive_safety",
    "BoundedReader",
]
