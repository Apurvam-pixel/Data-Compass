"""Identifier and audit metadata utilities.

Principles (see docs/DATA_INVARIANTS.md for the full rationale):

1. Row position is never a permanent identity. Spreadsheet row numbers,
   list indices, or dict insertion order must never be relied upon as a
   stable identifier once data has been ingested.
2. Every persisted record gets a generated, stable, opaque identifier
   (``new_id``) at the moment it is first created. That identifier does not
   change even if the record's content is later corrected.
3. Where an entity's identity *should* be derivable from its content (e.g.
   "the same source file appearing twice should register as the same
   source file"), a deterministic identifier (``deterministic_id``) is used
   instead of a random one, so re-processing the same input is idempotent.
4. All persisted records carry audit timestamps: ``created_at`` (set once)
   and ``updated_at`` (set on every mutation). Timestamps are timezone-aware
   UTC.
5. Nothing in this module deletes or mutates history; deterministic and
   random IDs are pure functions / generators only.
6. Timestamps are always parsed back through ``parse_utc_iso`` rather
   than ad hoc ``datetime.fromisoformat`` calls scattered around the
   codebase, so round-tripping stays centralized and consistent.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone


def new_id() -> str:
    """Generate a new random, globally-unique identifier (UUID4 string).

    Use for entities whose identity is *not* derivable from their content:
    e.g. an ingestion run, a review case, a generated classification.
    """
    return str(uuid.uuid4())


def deterministic_id(*parts: str, namespace: str = "data-compass") -> str:
    """Generate a stable identifier derived from content.

    Given the same ``parts`` (in the same order) and ``namespace``, this
    always returns the same identifier. Use for entities whose identity
    should be recognized across repeated processing runs: e.g. a source
    file identified by (absolute path, size, modified time) or (content
    hash), so re-scanning a source archive does not create duplicate
    registry entries.

    Implemented as a SHA-256 hash over the namespace and parts, formatted
    as a UUID5-style string for readability and drop-in compatibility with
    columns expecting UUID-shaped strings.
    """
    joined = "\x1f".join([namespace, *parts])
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()
    # Format as a UUID-like string (not a real UUID5, but UUID-shaped).
    return f"{digest[0:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


def utcnow() -> datetime:
    """Return the current UTC time, timezone-aware.

    Centralized so all audit timestamps use a single, consistent, testable
    source of "now".
    """
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return utcnow().isoformat()


def parse_utc_iso(value: str) -> datetime:
    """Parse an ISO-8601 timestamp string back into a timezone-aware
    UTC ``datetime``.

    Accepts both the ``+00:00`` offset form produced by ``utcnow_iso``
    and a trailing ``Z`` (common in external/interchange data), so
    round-tripping a value this module produced is always safe, and
    parsing a reasonable external UTC timestamp does not require a
    separate helper. Naive (timezone-less) strings are rejected --
    every persisted Data Compass timestamp must carry explicit UTC
    offset information; see docs/DATA_INVARIANTS.md.
    """
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        raise ValueError(f"Timestamp {value!r} is not timezone-aware; expected UTC offset.")
    return parsed.astimezone(timezone.utc)


__all__ = ["new_id", "deterministic_id", "utcnow", "utcnow_iso", "parse_utc_iso"]
