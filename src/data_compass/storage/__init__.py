"""Minimal persistence bootstrap (SQLite). See database.py for the full
persistence decision and rationale; runs_repository.py / audit_repository.py
for the Prompt 2 storage boundary over processing runs and audit events;
source_root_repository.py / content_repository.py /
source_observation_repository.py / archive_repository.py for the Prompt 3
source-custody storage boundary."""

from __future__ import annotations

from data_compass.storage.archive_repository import ArchiveObjectRepository
from data_compass.storage.audit_repository import AuditEventRepository
from data_compass.storage.content_repository import ContentObjectRepository
from data_compass.storage.database import (
    apply_migrations,
    applied_migrations,
    bootstrap_database,
    database_health,
    database_status,
    get_connection,
    latest_known_schema_version,
    transaction,
)
from data_compass.storage.runs_repository import RunRepository
from data_compass.storage.source_observation_repository import SourceObservationRepository
from data_compass.storage.source_root_repository import SourceRootRepository

__all__ = [
    "get_connection",
    "transaction",
    "apply_migrations",
    "applied_migrations",
    "bootstrap_database",
    "database_status",
    "database_health",
    "latest_known_schema_version",
    "RunRepository",
    "AuditEventRepository",
    "SourceRootRepository",
    "ContentObjectRepository",
    "SourceObservationRepository",
    "ArchiveObjectRepository",
]
