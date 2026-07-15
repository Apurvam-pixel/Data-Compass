"""Minimal persistence bootstrap (SQLite). See database.py for the full
persistence decision and rationale."""

from __future__ import annotations

from data_compass.storage.database import (
    apply_migrations,
    applied_migrations,
    bootstrap_database,
    database_status,
    get_connection,
)

__all__ = [
    "get_connection",
    "apply_migrations",
    "applied_migrations",
    "bootstrap_database",
    "database_status",
]
