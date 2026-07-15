"""Application service: portable source manifest export.

Produces a JSON snapshot of the source custody registry (source roots,
content objects, source observations, archive objects) that can be
inspected, diffed, or handed to another machine -- without embedding
this machine's absolute filesystem paths by default (see
docs/SOURCE_CUSTODY.md "Portable manifest export").

Only ``SourceRoot.root_path`` is machine-specific/operational (see
``data_compass.domain.source``); every other field already is portable
identity (IDs, labels, relative paths, content digests, archive
*relative* paths). ``include_machine_paths=True`` is opt-in and clearly
labeled in the manifest itself, for the rare case a human genuinely
wants to see/record the current on-disk locations (e.g. for a manual
migration).

Performance discipline: this walks potentially every row in each of the
four registry tables, but never issues a single unbounded SQL query to
do so -- it pages through each repository's existing bounded ``list``
methods until a page comes back empty, matching the "no query without a
LIMIT" rule used everywhere else in ``data_compass.storage``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from data_compass.identifiers import utcnow_iso
from data_compass.storage.archive_repository import ArchiveObjectRepository
from data_compass.storage.content_repository import ContentObjectRepository
from data_compass.storage.database import get_connection
from data_compass.storage.source_observation_repository import SourceObservationRepository
from data_compass.storage.source_root_repository import SourceRootRepository

#: Manifest schema version, independent of the database schema_migrations
#: version -- bump this if the *manifest's own* JSON shape changes in a
#: way older manifest readers could not tolerate.
MANIFEST_VERSION = 1

#: Page size used internally while paging through each table for export.
#: Not user-configurable: this is purely an implementation detail of how
#: the full export is assembled without an unbounded query.
_EXPORT_PAGE_SIZE = 500


def _paginate(list_fn) -> list[Any]:
    """Call ``list_fn(limit=..., offset=...)`` repeatedly until an empty
    page is returned, accumulating every row. Bounded per-call, unbounded
    only in aggregate (which is the whole point of an export). Callers
    pass a closure that already has its repository/connection/filter
    arguments bound, so this helper stays generic across all four
    repositories' slightly different ``list`` signatures."""
    results: list[Any] = []
    offset = 0
    while True:
        page = list_fn(limit=_EXPORT_PAGE_SIZE, offset=offset)
        if not page:
            break
        results.extend(page)
        offset += len(page)
    return results


class ManifestService:
    """Application service for exporting a portable source manifest."""

    def __init__(self, database_file: Path) -> None:
        self._database_file = database_file
        self._roots = SourceRootRepository()
        self._content = ContentObjectRepository()
        self._observations = SourceObservationRepository()
        self._archives = ArchiveObjectRepository()

    def build_manifest(
        self,
        *,
        include_machine_paths: bool = False,
        current_observations_only: bool = True,
        source_root_id: str | None = None,
    ) -> dict[str, Any]:
        """Build the manifest as a plain JSON-serializable dict.

        ``include_machine_paths`` controls whether each source root's
        current ``root_path`` (this machine's access path -- not
        portable identity) is included. Defaults to excluded.

        ``source_root_id`` optionally scopes the manifest to a single
        source root's observations (content/archive objects are still
        exported in full, since they may be shared across roots).
        """
        conn = get_connection(self._database_file)
        try:
            source_roots = _paginate(
                lambda *, limit, offset: self._roots.list(
                    conn, active_only=False, limit=limit, offset=offset
                )
            )
            content_objects = _paginate(
                lambda *, limit, offset: self._content.list(conn, limit=limit, offset=offset)
            )
            archive_objects = _paginate(
                lambda *, limit, offset: self._archives.list(conn, limit=limit, offset=offset)
            )

            if source_root_id is not None:
                self._roots.require(conn, source_root_id)
                observations = _paginate(
                    lambda *, limit, offset: self._observations.list_by_root(
                        conn,
                        source_root_id,
                        current_only=current_observations_only,
                        limit=limit,
                        offset=offset,
                    )
                )
                source_roots = [r for r in source_roots if r.source_root_id == source_root_id]
            else:
                observations = []
                for root in source_roots:
                    observations.extend(
                        _paginate(
                            lambda *, limit, offset, _rid=root.source_root_id: (
                                self._observations.list_by_root(
                                    conn,
                                    _rid,
                                    current_only=current_observations_only,
                                    limit=limit,
                                    offset=offset,
                                )
                            )
                        )
                    )
        finally:
            conn.close()

        def source_root_to_dict(root) -> dict[str, Any]:
            data = {
                "source_root_id": root.source_root_id,
                "label": root.label,
                "active": root.active,
                "created_at": root.created_at.isoformat(),
                "metadata": root.metadata,
            }
            if include_machine_paths:
                data["root_path"] = root.root_path
            return data

        def observation_to_dict(obs) -> dict[str, Any]:
            return {
                "observation_id": obs.observation_id,
                "source_root_id": obs.source_root_id,
                "relative_path": obs.relative_path,
                "filename": obs.filename,
                "extension": obs.extension,
                "file_classification": obs.file_classification.value,
                "content_id": obs.content_id,
                "observed_size_bytes": obs.observed_size_bytes,
                "observed_mtime": obs.observed_mtime.isoformat() if obs.observed_mtime else None,
                "discovery_run_id": obs.discovery_run_id,
                "discovered_at": obs.discovered_at.isoformat(),
                "last_confirmed_at": obs.last_confirmed_at.isoformat(),
                "last_confirmed_run_id": obs.last_confirmed_run_id,
                "outcome": obs.outcome.value,
                "is_current": obs.is_current,
                "failure_category": obs.failure_category,
                "failure_code": obs.failure_code,
                "failure_message": obs.failure_message,
            }

        def content_object_to_dict(content) -> dict[str, Any]:
            return {
                "content_id": content.content_id,
                "algorithm": content.algorithm,
                "digest": content.digest,
                "size_bytes": content.size_bytes,
                "first_seen_at": content.first_seen_at.isoformat(),
            }

        def archive_object_to_dict(archive) -> dict[str, Any]:
            return {
                "archive_id": archive.archive_id,
                "content_id": archive.content_id,
                "archive_relative_path": archive.archive_relative_path,
                "algorithm": archive.algorithm,
                "digest": archive.digest,
                "size_bytes": archive.size_bytes,
                "status": archive.status.value,
                "archived_at": archive.archived_at.isoformat(),
                "last_verified_at": (
                    archive.last_verified_at.isoformat() if archive.last_verified_at else None
                ),
            }

        return {
            "manifest_version": MANIFEST_VERSION,
            "generated_at": utcnow_iso(),
            "includes_machine_paths": include_machine_paths,
            "includes_historical_observations": not current_observations_only,
            "source_roots": [source_root_to_dict(r) for r in source_roots],
            "content_objects": [content_object_to_dict(c) for c in content_objects],
            "source_observations": [observation_to_dict(o) for o in observations],
            "archive_objects": [archive_object_to_dict(a) for a in archive_objects],
        }

    def export_to_file(
        self,
        destination: Path,
        *,
        include_machine_paths: bool = False,
        current_observations_only: bool = True,
        source_root_id: str | None = None,
    ) -> Path:
        """Build the manifest and write it as pretty-printed JSON to
        ``destination``. Returns ``destination`` for convenience."""
        manifest = self.build_manifest(
            include_machine_paths=include_machine_paths,
            current_observations_only=current_observations_only,
            source_root_id=source_root_id,
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2, sort_keys=False)
            fh.write("\n")
        return destination


__all__ = ["ManifestService", "MANIFEST_VERSION"]
