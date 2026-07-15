"""Minimal persistence bootstrap (SQLite). See database.py for the full
persistence decision and rationale, and runs_repository.py /
audit_repository.py for the Prompt 2 storage boundary over processing
runs and audit events."""

from __future__ import annotations

from data_compass.storage.audit_repository import AuditEventRepository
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
]
