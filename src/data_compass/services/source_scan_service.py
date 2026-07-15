"""Application service: source discovery and registration orchestration.

This is the one place that ties together discovery
(``data_compass.infra.discovery``), fingerprinting
(``data_compass.infra.fingerprint``), immutable archiving
(``data_compass.infra.archive_store``), the source registry
(``data_compass.storage.source_root_repository`` /
``content_repository`` / ``source_observation_repository`` /
``archive_repository``), processing runs
(``data_compass.services.run_service``), and audit events into one
coherent operation: scanning a registered source root.

No SQL and no direct filesystem policy decisions live here that
duplicate what the infra/storage layers already own -- this module only
sequences calls to them and decides, file by file, which of the
identity-model scenarios documented in ``data_compass.domain.source``
applies (new file, idempotent re-confirmation, changed content,
unreadable/unstable file).

Audit event granularity policy (see docs/SOURCE_CUSTODY.md "Audit event
granularity"): a scan emits exactly two audit events regardless of how
many files it processes -- ``run_created``/``run_started`` and
``run_completed``/``run_failed`` (via ``RunService``), plus one
``source_scan_summary`` event carrying the full aggregate counters. It
never emits one audit event per file; that would flood the audit log
without adding information beyond what the aggregate counters and the
(bounded, queryable) ``source_observations`` table already provide.

Failure/warning policy (see docs/SOURCE_CUSTODY.md "Failure and warning
policy"):

- An isolated file problem (permission error, file vanished mid-scan,
  file appeared to change while being hashed) never aborts the run. It
  is recorded as a ``FAILED``/``UNSTABLE`` source observation and
  counted; the run still completes, marked
  ``completed_with_warnings`` if any such file existed.
- An integrity-threatening problem (the archive store detects that an
  existing archived object's bytes do not match its recorded
  fingerprint -- ``ArchiveIntegrityError``) aborts the run: it is not
  safe to continue custody operations once that has been observed. The
  run is marked ``failed`` with category ``INTERNAL`` and the exception
  re-raised so the caller is not left thinking the scan succeeded.
- The source root's path itself being missing/not a directory at scan
  time (as opposed to a file beneath it) is also run-level: nothing can
  be scanned, so the run is marked ``failed`` with category
  ``OPERATIONAL`` before any discovery is attempted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from data_compass.config.paths import WorkspaceLayout
from data_compass.domain.audit import new_audit_event
from data_compass.domain.runs import FailureCategory, RunStatus
from data_compass.domain.source import (
    ArchiveObject,
    ArchiveStatus,
    FileClassification,
    ObservationOutcome,
    SourceObservation,
)
from data_compass.exceptions import ValidationError
from data_compass.identifiers import new_id, utcnow
from data_compass.infra.archive_store import ArchiveIntegrityError
from data_compass.infra.archive_store import store as archive_store_write
from data_compass.infra.discovery import discover
from data_compass.infra.fingerprint import (
    FingerprintReadError,
    UnstableFileError,
    compute_fingerprint,
    safe_extension,
)
from data_compass.logging import get_logger
from data_compass.services.run_service import RunService
from data_compass.storage.archive_repository import ArchiveObjectRepository, compute_archive_id
from data_compass.storage.audit_repository import AuditEventRepository
from data_compass.storage.content_repository import ContentObjectRepository, compute_content_id
from data_compass.storage.database import get_connection, transaction
from data_compass.storage.source_observation_repository import SourceObservationRepository
from data_compass.storage.source_root_repository import SourceRootRepository

logger = get_logger(__name__)


@dataclass(frozen=True)
class ScanResult:
    """Outcome of one source-root scan."""

    run_id: str
    source_root_id: str
    status: RunStatus
    counters: dict[str, int] = field(default_factory=dict)


class SourceScanService:
    """Application service for scanning a registered source root."""

    def __init__(self, database_file: Path, workspace: WorkspaceLayout) -> None:
        self._database_file = database_file
        self._workspace = workspace
        self._runs = RunService(database_file)
        self._roots = SourceRootRepository()
        self._content = ContentObjectRepository()
        self._observations = SourceObservationRepository()
        self._archives = ArchiveObjectRepository()
        self._events = AuditEventRepository()

    def scan(self, source_root_id: str, *, archive: bool = True) -> ScanResult:
        """Scan a registered, active source root: discover files beneath
        it, fingerprint each one, optionally archive it, and record/update
        its source-observation registry entry.

        Idempotent: re-running a scan against unchanged files updates
        only their confirmation timestamp (see
        ``SourceObservationRepository.update_confirmation``); it never
        creates duplicate registry rows for the same (source_root, path)
        pair, and never creates duplicate content objects or archive
        copies for the same bytes (see
        ``ContentObjectRepository.get_or_create`` and
        ``data_compass.infra.archive_store.store``).
        """
        precheck_conn = get_connection(self._database_file)
        try:
            source_root = self._roots.require(precheck_conn, source_root_id)
        finally:
            precheck_conn.close()

        if not source_root.active:
            raise ValidationError(
                f"Source root {source_root_id!r} is not active; reactivate it before scanning.",
                details={"source_root_id": source_root_id},
            )

        run = self._runs.create_run(
            "source_scan",
            context={"source_root_id": source_root_id, "label": source_root.label},
        )
        self._runs.start_run(run.run_id)

        root_path = Path(source_root.root_path)
        if not root_path.exists() or not root_path.is_dir():
            self._runs.fail_run(
                run.run_id,
                category=FailureCategory.OPERATIONAL,
                code="source_root_path_missing",
                message=f"Source root path is missing or not a directory: {root_path}",
                context={"root_path": str(root_path)},
            )
            return ScanResult(
                run_id=run.run_id, source_root_id=source_root_id, status=RunStatus.FAILED
            )

        counters = {
            "candidate_data": 0,
            "unsupported": 0,
            "registered": 0,
            "reconfirmed": 0,
            "superseded": 0,
            "unstable": 0,
            "failed": 0,
            "archived_new": 0,
            "archived_reused": 0,
        }

        entries, discovery_counters = discover(
            root_path, excluded_absolute_paths=(self._workspace.root,)
        )
        counters["directories_visited"] = discovery_counters.directories_visited
        counters["directories_skipped_excluded"] = discovery_counters.directories_skipped_excluded
        counters["ignored"] = discovery_counters.files_ignored

        conn = get_connection(self._database_file)
        try:
            for entry in entries:
                if entry.classification is FileClassification.CANDIDATE_DATA:
                    counters["candidate_data"] += 1
                else:
                    counters["unsupported"] += 1

                try:
                    self._process_entry(
                        conn,
                        source_root_id=source_root_id,
                        run_id=run.run_id,
                        entry=entry,
                        archive_enabled=archive,
                        counters=counters,
                    )
                except ArchiveIntegrityError as exc:
                    logger.error(
                        "Archive integrity failure while scanning %s: %s",
                        entry.relative_path,
                        exc,
                    )
                    self._runs.fail_run(
                        run.run_id,
                        category=FailureCategory.INTERNAL,
                        code="archive_integrity_error",
                        message=str(exc),
                        context={"relative_path": entry.relative_path, **exc.details},
                    )
                    raise
        finally:
            conn.close()

        with_warnings = counters["unstable"] > 0 or counters["failed"] > 0
        completed = self._runs.complete_run(
            run.run_id, summary=counters, with_warnings=with_warnings
        )

        summary_conn = get_connection(self._database_file)
        try:
            with transaction(summary_conn):
                self._events.append(
                    summary_conn,
                    new_audit_event(
                        "source_scan_summary",
                        run_id=run.run_id,
                        payload={"source_root_id": source_root_id, **counters},
                    ),
                )
        finally:
            summary_conn.close()

        return ScanResult(
            run_id=run.run_id,
            source_root_id=source_root_id,
            status=completed.status,
            counters=counters,
        )

    def _process_entry(
        self,
        conn,
        *,
        source_root_id: str,
        run_id: str,
        entry,
        archive_enabled: bool,
        counters: dict[str, int],
    ) -> None:
        now = utcnow()
        existing = self._observations.get_current(conn, source_root_id, entry.relative_path)

        if entry.error is not None:
            self._write_terminal_observation(
                conn,
                source_root_id=source_root_id,
                run_id=run_id,
                entry=entry,
                existing=existing,
                now=now,
                outcome=ObservationOutcome.FAILED,
                failure_category="io_error",
                failure_code="discovery_error",
                failure_message=entry.error,
            )
            counters["failed"] += 1
            return

        try:
            fingerprint = compute_fingerprint(entry.absolute_path)
        except UnstableFileError as exc:
            self._write_terminal_observation(
                conn,
                source_root_id=source_root_id,
                run_id=run_id,
                entry=entry,
                existing=existing,
                now=now,
                outcome=ObservationOutcome.UNSTABLE,
                failure_category="unstable_file",
                failure_code="content_changed_during_read",
                failure_message=str(exc),
            )
            counters["unstable"] += 1
            return
        except FingerprintReadError as exc:
            self._write_terminal_observation(
                conn,
                source_root_id=source_root_id,
                run_id=run_id,
                entry=entry,
                existing=existing,
                now=now,
                outcome=ObservationOutcome.FAILED,
                failure_category="io_error",
                failure_code="read_error",
                failure_message=str(exc),
            )
            counters["failed"] += 1
            return

        with transaction(conn):
            content_object, _content_created = self._content.get_or_create(
                conn,
                algorithm=fingerprint.algorithm,
                digest=fingerprint.digest,
                size_bytes=fingerprint.size_bytes,
            )

            if existing is not None and existing.content_id == content_object.content_id:
                self._observations.update_confirmation(
                    conn,
                    existing.observation_id,
                    last_confirmed_at=now.isoformat(),
                    last_confirmed_run_id=run_id,
                )
                counters["reconfirmed"] += 1
            else:
                if existing is not None:
                    self._observations.mark_not_current(conn, existing.observation_id)
                    counters["superseded"] += 1
                new_observation = SourceObservation(
                    observation_id=new_id(),
                    source_root_id=source_root_id,
                    relative_path=entry.relative_path,
                    filename=entry.filename,
                    extension=entry.extension,
                    file_classification=entry.classification,
                    content_id=content_object.content_id,
                    observed_size_bytes=fingerprint.size_bytes,
                    observed_mtime=now,
                    discovery_run_id=run_id,
                    discovered_at=now,
                    last_confirmed_at=now,
                    last_confirmed_run_id=run_id,
                    outcome=ObservationOutcome.REGISTERED,
                    is_current=True,
                )
                self._observations.create(conn, new_observation)
                counters["registered"] += 1

        if archive_enabled:
            self._ensure_archived(conn, entry=entry, fingerprint=fingerprint, counters=counters)

    def _write_terminal_observation(
        self,
        conn,
        *,
        source_root_id: str,
        run_id: str,
        entry,
        existing,
        now,
        outcome: ObservationOutcome,
        failure_category: str,
        failure_code: str,
        failure_message: str,
    ) -> None:
        """Record a FAILED/UNSTABLE observation as the new current row for
        this path. The prior current row (if any) is preserved with
        ``is_current=False``, never overwritten -- this is a safe-to-retry
        outcome, not a claim that the file's last known content changed."""
        with transaction(conn):
            if existing is not None:
                self._observations.mark_not_current(conn, existing.observation_id)
            observation = SourceObservation(
                observation_id=new_id(),
                source_root_id=source_root_id,
                relative_path=entry.relative_path,
                filename=entry.filename,
                extension=entry.extension,
                file_classification=entry.classification,
                content_id=None,
                observed_size_bytes=None,
                observed_mtime=None,
                discovery_run_id=run_id,
                discovered_at=now,
                last_confirmed_at=now,
                last_confirmed_run_id=run_id,
                outcome=outcome,
                is_current=True,
                failure_category=failure_category,
                failure_code=failure_code,
                failure_message=failure_message,
            )
            self._observations.create(conn, observation)

    def _ensure_archived(self, conn, *, entry, fingerprint, counters: dict[str, int]) -> None:
        """Archive the content object for ``entry`` if it is not already
        archived. Content-addressed dedup means this is a no-op copy (just
        a verify) when the same bytes have already been archived via any
        path/source root."""
        content_id = compute_content_id(fingerprint.algorithm, fingerprint.digest)
        existing_archive = self._archives.get_by_content_id(conn, content_id)
        if existing_archive is not None:
            counters["archived_reused"] += 1
            return

        extension = safe_extension(entry.filename)
        result = archive_store_write(
            entry.absolute_path,
            archive_root=self._workspace.source_archive,
            algorithm=fingerprint.algorithm,
            digest=fingerprint.digest,
            size_bytes=fingerprint.size_bytes,
            extension=extension,
        )

        archive_id = compute_archive_id(content_id)
        archive_object = ArchiveObject(
            archive_id=archive_id,
            content_id=content_id,
            archive_relative_path=result.archive_relative_path,
            algorithm=fingerprint.algorithm,
            digest=fingerprint.digest,
            size_bytes=fingerprint.size_bytes,
            status=ArchiveStatus.VERIFIED,
            archived_at=utcnow(),
        )
        with transaction(conn):
            existing_again = self._archives.get_by_content_id(conn, content_id)
            if existing_again is None:
                self._archives.create(conn, archive_object)
                counters["archived_new"] += 1
            else:
                counters["archived_reused"] += 1


__all__ = ["SourceScanService", "ScanResult"]
