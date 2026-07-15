"""Source custody domain models: source roots, content identity, source
observations (occurrences/locations), and archive objects.

Framework-free, like the rest of ``data_compass.domain``: no SQL, no file
I/O. Persistence lives in ``data_compass.storage``; filesystem operations
(discovery, hashing, archiving) live in ``data_compass.infra``;
orchestration lives in ``data_compass.services``.

See docs/DOMAIN_VOCABULARY.md for the canonical meaning of every term
used here, and docs/SOURCE_CUSTODY.md for the full design write-up
(portability model, identity model, idempotency, archive layout).

Core principle (Prompt 3): **content identity, source occurrence, and
change history are three different things and must never be collapsed
into one field**:

- :class:`ContentObject` is *what bytes* were observed (deduplicated by
  cryptographic digest, independent of any path or filename).
- :class:`SourceObservation` is *where and when* those bytes (or an
  attempt to read them) were observed -- a specific path beneath a
  specific source root, at a specific time, discovered by a specific
  processing run.
- History is preserved by never overwriting a :class:`SourceObservation`
  in place when its content changes: the old row is marked no longer
  current (``is_current=False``) and a new row becomes current.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class FileClassification(str, Enum):
    """What kind of file was discovered, by extension only (see
    docs/SOURCE_CUSTODY.md "Extension and MIME assumptions" -- this is
    *not* a claim that the file is a valid, parseable workbook/CSV; that
    verification belongs to Prompts 4-5)."""

    CANDIDATE_DATA = "candidate_data"
    """Extension matches an anticipated marketing-data format (.xlsx,
    .xlsm, .xls, .csv)."""

    UNSUPPORTED = "unsupported"
    """A regular file that was discovered and is still fingerprinted and
    archived for custody/audit purposes, but is not an anticipated
    data-file extension."""

    IGNORED = "ignored"
    """A file deliberately excluded from custody entirely (OS/editor
    junk files such as ``.DS_Store``, ``Thumbs.db``, ``desktop.ini``) --
    never fingerprinted, never archived, never given a source
    observation row. See docs/SOURCE_CUSTODY.md for the exact list."""


class ObservationOutcome(str, Enum):
    """What happened when a specific path was observed during a scan."""

    REGISTERED = "registered"
    """Fingerprinted (and, if enabled, archived) successfully."""

    UNSTABLE = "unstable"
    """The file appeared to change while being read/hashed; no content
    identity could be safely assigned. Safe to retry on a later scan."""

    FAILED = "failed"
    """Could not be read (permission error, disappeared mid-scan, etc.).
    Safe to retry on a later scan."""


class ArchiveStatus(str, Enum):
    """Lifecycle status of an archived content object."""

    PENDING = "pending"
    """An archive row exists but has not yet been confirmed written and
    verified (should not normally be observed at rest; see
    docs/SOURCE_CUSTODY.md "Atomic and crash-safe archive copy")."""

    VERIFIED = "verified"
    """Archived and its fingerprint has been confirmed to match the
    expected content identity."""

    CORRUPT = "corrupt"
    """A verification pass found the archived bytes do not match the
    expected fingerprint."""

    MISSING = "missing"
    """A verification pass found the archive file no longer exists on
    disk."""


@dataclass(frozen=True)
class SourceRoot:
    """A user-registered, explicitly-scanned filesystem location.

    ``root_path`` is the *current machine's* access path -- it is
    operational data (where to find these files on **this** machine
    right now), not portable identity. Portability comes from
    ``source_root_id`` + ``label`` remaining stable even if the same
    logical root is later re-registered at a different path on a
    different machine (e.g. after a restore to a new drive letter) --
    see docs/SOURCE_CUSTODY.md "Source location and portability model".
    """

    source_root_id: str
    label: str
    root_path: str
    created_at: datetime
    active: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ContentObject:
    """Content identity: exact bytes, identified by a cryptographic
    fingerprint, independent of filename, path, or modified time."""

    content_id: str
    algorithm: str
    digest: str
    size_bytes: int
    first_seen_at: datetime


@dataclass(frozen=True)
class SourceObservation:
    """A single recorded state of "this content (or lack thereof) was
    observed at this path beneath this source root, as of this time".

    ``content_id`` is ``None`` when the observation's outcome is
    ``UNSTABLE`` or ``FAILED`` -- no content identity could be safely
    assigned. ``is_current`` is ``True`` for exactly one row per
    (source_root_id, relative_path) at a time; an older row is retained
    with ``is_current=False`` when the path's content changes, so
    history is never silently overwritten.
    """

    observation_id: str
    source_root_id: str
    relative_path: str
    filename: str
    extension: str
    file_classification: FileClassification
    discovery_run_id: str
    discovered_at: datetime
    last_confirmed_at: datetime
    last_confirmed_run_id: str
    outcome: ObservationOutcome
    is_current: bool = True
    content_id: str | None = None
    observed_size_bytes: int | None = None
    observed_mtime: datetime | None = None
    failure_category: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None


@dataclass(frozen=True)
class ArchiveObject:
    """The immutable, content-addressed archived copy of a
    :class:`ContentObject`. At most one archive object exists per
    content object; many source observations may point at the same
    content object and therefore share this one archive object."""

    archive_id: str
    content_id: str
    archive_relative_path: str
    algorithm: str
    digest: str
    size_bytes: int
    status: ArchiveStatus
    archived_at: datetime
    last_verified_at: datetime | None = None


__all__ = [
    "FileClassification",
    "ObservationOutcome",
    "ArchiveStatus",
    "SourceRoot",
    "ContentObject",
    "SourceObservation",
    "ArchiveObject",
]
