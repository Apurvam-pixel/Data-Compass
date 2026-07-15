"""Exception hierarchy for Data Compass.

Design principles (see docs/DECISIONS.md):

- All Data Compass exceptions derive from ``DataCompassError`` so callers can
  catch application errors distinctly from unrelated third-party exceptions.
- Exceptions are organized by architectural concern, not by every possible
  failure mode. Later prompts may add narrow subclasses when a real need
  arises; do not pre-create speculative exception types.
- Exceptions must carry enough context (message, and optional ``details``
  dict) to explain *what* failed and, where relevant, *where* (which file,
  path, or record) -- consistent with the provenance principle that nothing
  should fail or be skipped silently.
"""

from __future__ import annotations

from typing import Any


class DataCompassError(Exception):
    """Base class for all Data Compass application errors."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:  # pragma: no cover - trivial
        if self.details:
            return f"{self.message} | details={self.details}"
        return self.message


class ConfigurationError(DataCompassError):
    """Raised when application configuration is missing, invalid, or unsafe."""


class WorkspaceError(DataCompassError):
    """Raised when the Data Compass workspace cannot be resolved, created,
    or validated (e.g. an unwritable or unsafe workspace root)."""


class StorageError(DataCompassError):
    """Raised when the persistence layer (database, migrations, schema
    bootstrap) fails."""


class ValidationError(DataCompassError):
    """Raised when input data fails validation rules."""


class NotFoundError(DataCompassError):
    """Raised when a requested resource (record, file, entity) does not
    exist."""


__all__ = [
    "DataCompassError",
    "ConfigurationError",
    "WorkspaceError",
    "StorageError",
    "ValidationError",
    "NotFoundError",
]
