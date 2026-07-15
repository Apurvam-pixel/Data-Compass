"""Application service: source-root registration and management.

Mirrors ``RunService``'s connection/transaction ownership pattern: each
method opens its own connection, does its work in exactly one
``transaction()`` block, and closes the connection before returning. No
SQL lives here -- only ``SourceRootRepository``.

Explicit registration only (see docs/SOURCE_CUSTODY.md "Source location
and portability model"): Data Compass never crawls arbitrary drives on
its own. A human names a location and gives it a label; that is the only
way a source root comes into existence.

Workspace self-ingestion protection (mandatory, see docs/SOURCE_CUSTODY.md
"Workspace overlap protection"): a source root must never equal, contain,
or be contained by the Data Compass workspace root. Without this check, a
source-root registration could point the discovery walker at the
workspace's own ``source_archive``/``database`` directories, corrupting
the custody chain by archiving Data Compass's own internal files as if
they were customer data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from data_compass.domain.audit import new_audit_event
from data_compass.domain.source import SourceRoot
from data_compass.exceptions import ValidationError, WorkspaceError
from data_compass.identifiers import new_id, utcnow
from data_compass.logging import get_logger
from data_compass.storage.audit_repository import AuditEventRepository
from data_compass.storage.database import get_connection, transaction
from data_compass.storage.source_root_repository import DEFAULT_LIST_LIMIT, SourceRootRepository

logger = get_logger(__name__)


def _relationship(candidate: Path, other: Path) -> str | None:
    """Return a short description of how ``candidate`` overlaps ``other``,
    or ``None`` if there is no overlap at all ("safely outside").

    Both paths are assumed already resolved (``Path.resolve()``). Pure
    path-string logic -- no filesystem access -- so it is trivially unit
    testable for all four documented scenarios.
    """
    if candidate == other:
        return "identical to"
    if other.is_relative_to(candidate):
        return "an ancestor of"
    if candidate.is_relative_to(other):
        return "nested inside"
    return None


class SourceRootService:
    """Application service for registering and managing source roots."""

    def __init__(self, database_file: Path, workspace_root: Path) -> None:
        self._database_file = database_file
        self._workspace_root = Path(workspace_root).expanduser().resolve()
        self._roots = SourceRootRepository()
        self._events = AuditEventRepository()

    def register(
        self,
        *,
        label: str,
        root_path: str | Path,
        metadata: dict[str, Any] | None = None,
    ) -> SourceRoot:
        """Register a new source root.

        Raises :class:`ValidationError` if ``label`` is empty, the path
        does not exist or is not a directory, or the label is already in
        use. Raises :class:`WorkspaceError` if the path overlaps the Data
        Compass workspace root in any of the disallowed ways (see module
        docstring) -- this check runs *before* any database write.
        """
        if not label or not label.strip():
            raise ValidationError("A source root label must be a non-empty string.")

        resolved_path = Path(root_path).expanduser().resolve()
        if not resolved_path.exists():
            raise ValidationError(
                f"Source root path does not exist: {resolved_path}",
                details={"root_path": str(resolved_path)},
            )
        if not resolved_path.is_dir():
            raise ValidationError(
                f"Source root path is not a directory: {resolved_path}",
                details={"root_path": str(resolved_path)},
            )

        relationship = _relationship(resolved_path, self._workspace_root)
        if relationship is not None:
            raise WorkspaceError(
                f"Source root {resolved_path} is {relationship} the Data Compass "
                f"workspace ({self._workspace_root}); registering it would risk "
                "the workspace scanning/archiving its own internal files.",
                details={
                    "root_path": str(resolved_path),
                    "workspace_root": str(self._workspace_root),
                    "relationship": relationship,
                },
            )

        conn = get_connection(self._database_file)
        try:
            if self._roots.get_by_label(conn, label) is not None:
                raise ValidationError(
                    f"A source root labeled {label!r} is already registered.",
                    details={"label": label},
                )

            # Also guard against re-registering the exact same location
            # under a second label -- not one of the four mandated
            # workspace-overlap scenarios, but a straightforward extra
            # safety measure to avoid two source roots silently
            # double-archiving the same files.
            for existing_path in self._roots.list_active_root_paths(conn):
                if Path(existing_path) == resolved_path:
                    raise ValidationError(
                        f"Path {resolved_path} is already registered as an active "
                        "source root under a different label.",
                        details={"root_path": str(resolved_path)},
                    )

            source_root = SourceRoot(
                source_root_id=new_id(),
                label=label,
                root_path=str(resolved_path),
                created_at=utcnow(),
                active=True,
                metadata=metadata or {},
            )
            with transaction(conn):
                self._roots.create(conn, source_root)
                self._events.append(
                    conn,
                    new_audit_event(
                        "source_root_registered",
                        payload={
                            "source_root_id": source_root.source_root_id,
                            "label": label,
                            "root_path": str(resolved_path),
                        },
                    ),
                )
            logger.info("Registered source root %s (%s)", source_root.source_root_id, label)
            return source_root
        finally:
            conn.close()

    def get(self, source_root_id: str) -> SourceRoot:
        conn = get_connection(self._database_file)
        try:
            return self._roots.require(conn, source_root_id)
        finally:
            conn.close()

    def get_by_label(self, label: str) -> SourceRoot | None:
        conn = get_connection(self._database_file)
        try:
            return self._roots.get_by_label(conn, label)
        finally:
            conn.close()

    def list(
        self, *, active_only: bool = False, limit: int = DEFAULT_LIST_LIMIT, offset: int = 0
    ) -> list[SourceRoot]:
        conn = get_connection(self._database_file)
        try:
            return self._roots.list(conn, active_only=active_only, limit=limit, offset=offset)
        finally:
            conn.close()

    def deactivate(self, source_root_id: str) -> SourceRoot:
        """Mark a source root inactive. Never deletes it or any of its
        observations/history -- deactivation only affects whether future
        scans consider it, and whether it is offered for re-registration
        overlap checks."""
        conn = get_connection(self._database_file)
        try:
            with transaction(conn):
                self._roots.require(conn, source_root_id)
                self._roots.set_active(conn, source_root_id, False)
                self._events.append(
                    conn,
                    new_audit_event(
                        "source_root_deactivated",
                        payload={"source_root_id": source_root_id},
                    ),
                )
            return self._roots.require(conn, source_root_id)
        finally:
            conn.close()

    def reactivate(self, source_root_id: str) -> SourceRoot:
        conn = get_connection(self._database_file)
        try:
            with transaction(conn):
                self._roots.require(conn, source_root_id)
                self._roots.set_active(conn, source_root_id, True)
                self._events.append(
                    conn,
                    new_audit_event(
                        "source_root_reactivated",
                        payload={"source_root_id": source_root_id},
                    ),
                )
            return self._roots.require(conn, source_root_id)
        finally:
            conn.close()


__all__ = ["SourceRootService"]
