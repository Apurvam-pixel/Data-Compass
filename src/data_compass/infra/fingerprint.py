"""Streaming content fingerprinting.

Infrastructure concern (see docs/ARCHITECTURE.md package layout): this
module touches the real filesystem. Domain code never hashes files
itself; it consumes :class:`FingerprintResult` values produced here.

Algorithm: SHA-256 (``hashlib.sha256``), Data Compass's one standard
content-identity hash for Phase 1 -- see docs/DECISIONS.md for why. The
algorithm name is always recorded alongside the digest so a future
prompt could introduce a second algorithm without breaking existing
data (the schema already stores ``algorithm`` next to ``digest``, not an
implicit assumption).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from data_compass.exceptions import DataCompassError

ALGORITHM = "sha256"

#: Streaming chunk size. Chosen to keep memory use bounded regardless of
#: file size (a multi-gigabyte export must not be read into memory in
#: one piece) while staying large enough that Python-level loop overhead
#: is negligible for typical marketing spreadsheets.
CHUNK_SIZE = 1024 * 1024  # 1 MiB


class UnstableFileError(DataCompassError):
    """Raised when a file appears to have changed while it was being
    fingerprinted (see docs/SOURCE_CUSTODY.md "Detect file changes
    during observation"). Callers should record this as an ``unstable``
    observation outcome and allow a later retry -- never treat the
    digest computed alongside an unstable read as trustworthy content
    identity."""


class FingerprintReadError(DataCompassError):
    """Raised when a file cannot be read at all (permission error,
    disappeared mid-scan, I/O error). Distinct from
    :class:`UnstableFileError`: this is "could not read", not "read but
    the file was moving under us"."""


@dataclass(frozen=True)
class FingerprintResult:
    """The verified outcome of fingerprinting one file at one point in
    time. ``size_bytes`` is the size actually observed while hashing,
    not a separately-trusted `os.stat` value."""

    algorithm: str
    digest: str
    size_bytes: int


def _stat_signature(path: Path) -> tuple[int, float]:
    """A cheap, non-cryptographic "has this file plausibly changed"
    signature: (size, mtime). This is a best-effort consistency check,
    not a security guarantee -- a sufficiently adversarial or
    sufficiently coincidental change could evade it. See
    docs/SOURCE_CUSTODY.md for the documented limitation.
    """
    stat_result = path.stat()
    return (stat_result.st_size, stat_result.st_mtime)


def compute_fingerprint(path: Path, *, chunk_size: int = CHUNK_SIZE) -> FingerprintResult:
    """Stream-hash ``path`` and return its verified fingerprint.

    Reads the file in bounded-size chunks (never the whole file at once)
    and checks a before/after stat signature to detect a file that
    changed while being read.

    Raises :class:`FingerprintReadError` if the file cannot be opened or
    read. Raises :class:`UnstableFileError` if the file's (size, mtime)
    signature differs between the start and end of hashing.
    """
    try:
        before = _stat_signature(path)
    except OSError as exc:
        raise FingerprintReadError(
            f"Could not stat file before hashing: {path}",
            details={"path": str(path), "error": str(exc)},
        ) from exc

    hasher = hashlib.new(ALGORITHM)
    total_bytes = 0

    try:
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)
                total_bytes += len(chunk)
    except OSError as exc:
        raise FingerprintReadError(
            f"Could not read file while hashing: {path}",
            details={"path": str(path), "error": str(exc)},
        ) from exc

    try:
        after = _stat_signature(path)
    except OSError as exc:
        raise FingerprintReadError(
            f"Could not stat file after hashing: {path}",
            details={"path": str(path), "error": str(exc)},
        ) from exc

    if before != after:
        raise UnstableFileError(
            f"File changed while being fingerprinted: {path}",
            details={
                "path": str(path),
                "size_mtime_before": list(before),
                "size_mtime_after": list(after),
            },
        )

    return FingerprintResult(algorithm=ALGORITHM, digest=hasher.hexdigest(), size_bytes=total_bytes)


def safe_extension(filename: str) -> str:
    """Return a lowercased, filesystem-safe extension (including the
    leading dot) for ``filename``, or ``""`` if it has none. Used both
    for file classification and for naming archived objects -- never
    trusted as proof of file validity (see docs/SOURCE_CUSTODY.md
    "File extension and MIME assumptions")."""
    ext = Path(filename).suffix.lower()
    if not ext:
        return ""
    # Keep only a conservative character set; anything else collapses to
    # a generic, safe placeholder so it can never escape the intended
    # archive directory or confuse a filesystem.
    safe_chars = set("abcdefghijklmnopqrstuvwxyz0123456789.")
    if not set(ext).issubset(safe_chars) or len(ext) > 10:
        return ".bin"
    return ext


__all__ = [
    "ALGORITHM",
    "CHUNK_SIZE",
    "FingerprintResult",
    "UnstableFileError",
    "FingerprintReadError",
    "compute_fingerprint",
    "safe_extension",
]
