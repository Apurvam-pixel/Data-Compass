"""Immutable, content-addressed archive storage.

Infrastructure concern: the only module that writes into
``<workspace>/source_archive/``. See docs/SOURCE_CUSTODY.md "Immutable
archive design" for the full write-up.

Layout: ``source_archive/<algorithm>/<digest[0:2]>/<digest[2:4]>/<digest><ext>``
-- content-addressed (the path is *derived from* the verified digest,
never from the original filename), so identical content always maps to
the same archive path regardless of source path/filename/machine, and
two different pieces of content can never collide on the same path
(barring a hash collision, which is treated as an integrity emergency,
not a routine case).

Safety properties implemented here:

- Copy-then-verify-then-atomically-finalize: bytes are copied to a
  temporary file *on the same filesystem* as the final destination (a
  sibling ``.tmp-<random>`` file in the same two-level shard directory),
  re-hashed from the temporary file, and only ``os.replace()`` (atomic
  on POSIX and Windows when source/destination are on the same
  filesystem) is used to finalize -- so a reader can never observe a
  half-written archive object at the final path.
- If a valid archive object already exists at the destination, it is
  reused (verified, not blindly trusted) rather than recopied.
- If something already exists at the destination but does not match the
  expected digest, that is an integrity emergency
  (:class:`ArchiveIntegrityError`) -- never silently overwritten.
"""

from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from data_compass.exceptions import StorageError
from data_compass.infra.fingerprint import compute_fingerprint


class ArchiveIntegrityError(StorageError):
    """Raised when the archive destination for a given digest already
    contains different bytes than expected -- a serious integrity
    problem (hash collision or archive corruption), never silently
    resolved by overwriting."""


@dataclass(frozen=True)
class ArchiveWriteResult:
    """Outcome of a single archive-store operation."""

    archive_relative_path: str
    absolute_path: Path
    algorithm: str
    digest: str
    size_bytes: int
    reused_existing: bool


def archive_relative_path(algorithm: str, digest: str, extension: str) -> str:
    """Compute the content-addressed archive path, relative to the
    workspace's ``source_archive`` directory, for the given fingerprint.
    Pure function: does not touch the filesystem."""
    ext = extension if extension.startswith(".") or extension == "" else f".{extension}"
    return f"{algorithm}/{digest[0:2]}/{digest[2:4]}/{digest}{ext}"


def verify_archive_object(
    absolute_path: Path,
    *,
    expected_algorithm: str,
    expected_digest: str,
    expected_size: int,
    recompute: bool = True,
) -> tuple[bool, str]:
    """Verify an archived object against its expected fingerprint.

    Returns ``(ok, detail)``. Cheap checks (existence, size) always run;
    a full digest recomputation only runs when ``recompute=True`` (see
    docs/SOURCE_CUSTODY.md "Archive integrity verification" -- Phase 1
    deliberately does not recompute hashes for every object on every
    startup)."""
    if not absolute_path.exists():
        return False, "missing"
    try:
        actual_size = absolute_path.stat().st_size
    except OSError as exc:
        return False, f"stat error: {exc}"
    if actual_size != expected_size:
        return False, f"size mismatch (expected {expected_size}, found {actual_size})"

    if not recompute:
        return True, "size verified (fingerprint not recomputed)"

    result = compute_fingerprint(absolute_path)
    if result.algorithm != expected_algorithm or result.digest != expected_digest:
        return False, "fingerprint mismatch"
    return True, "fingerprint verified"


def store(
    source_path: Path,
    *,
    archive_root: Path,
    algorithm: str,
    digest: str,
    size_bytes: int,
    extension: str,
) -> ArchiveWriteResult:
    """Copy ``source_path`` into the content-addressed archive under
    ``archive_root``, verifying and atomically finalizing the result.

    If a valid archive object already exists for this fingerprint, it is
    verified and reused (no redundant copy). If something exists at the
    destination that does *not* match, raises
    :class:`ArchiveIntegrityError` rather than overwriting it.
    """
    rel_path = archive_relative_path(algorithm, digest, extension)
    final_path = archive_root / rel_path
    final_path.parent.mkdir(parents=True, exist_ok=True)

    if final_path.exists():
        ok, detail = verify_archive_object(
            final_path,
            expected_algorithm=algorithm,
            expected_digest=digest,
            expected_size=size_bytes,
            recompute=True,
        )
        if ok:
            return ArchiveWriteResult(
                archive_relative_path=rel_path,
                absolute_path=final_path,
                algorithm=algorithm,
                digest=digest,
                size_bytes=size_bytes,
                reused_existing=True,
            )
        raise ArchiveIntegrityError(
            f"Archive destination already exists with unexpected content: {final_path}",
            details={"path": str(final_path), "detail": detail, "expected_digest": digest},
        )

    temp_path = final_path.parent / f".tmp-{uuid.uuid4().hex}{extension or ''}"
    try:
        with source_path.open("rb") as src, temp_path.open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
            dst.flush()
            os.fsync(dst.fileno())

        ok, detail = verify_archive_object(
            temp_path,
            expected_algorithm=algorithm,
            expected_digest=digest,
            expected_size=size_bytes,
            recompute=True,
        )
        if not ok:
            raise ArchiveIntegrityError(
                f"Freshly-copied archive object failed verification: {source_path}",
                details={"path": str(temp_path), "detail": detail},
            )

        # Same-filesystem atomic finalization: the temp file lives in the
        # same shard directory as the final path, so os.replace() is an
        # atomic rename on both POSIX and Windows -- a reader can never
        # observe a partially-written file at `final_path`.
        os.replace(temp_path, final_path)
    except BaseException:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        raise

    return ArchiveWriteResult(
        archive_relative_path=rel_path,
        absolute_path=final_path,
        algorithm=algorithm,
        digest=digest,
        size_bytes=size_bytes,
        reused_existing=False,
    )


__all__ = [
    "ArchiveIntegrityError",
    "ArchiveWriteResult",
    "archive_relative_path",
    "verify_archive_object",
    "store",
]
