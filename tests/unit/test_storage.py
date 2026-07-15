"""Storage bootstrap tests: migrations apply cleanly and are idempotent."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.storage import (
    applied_migrations,
    bootstrap_database,
    database_status,
    get_connection,
)


class TestStorage(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_bootstrap_creates_database_file(self) -> None:
        db_file = self.tmp_path / "database" / "data_compass.db"
        conn = bootstrap_database(db_file)
        try:
            self.assertTrue(db_file.exists())
            self.assertIn("0001_initial", applied_migrations(conn))
        finally:
            conn.close()

    def test_bootstrap_is_idempotent(self) -> None:
        db_file = self.tmp_path / "database" / "data_compass.db"
        bootstrap_database(db_file).close()

        conn2 = bootstrap_database(db_file)
        try:
            row = conn2.execute("SELECT COUNT(*) AS n FROM workspace_info;").fetchone()
            self.assertEqual(row["n"], 1)
        finally:
            conn2.close()

    def test_database_status_before_and_after_bootstrap(self) -> None:
        db_file = self.tmp_path / "database" / "data_compass.db"
        status_before = database_status(db_file)
        self.assertFalse(status_before["exists"])

        bootstrap_database(db_file).close()

        status_after = database_status(db_file)
        self.assertTrue(status_after["exists"])
        self.assertIn("0001_initial", status_after["applied_migrations"])
        self.assertIsNotNone(status_after["workspace_info"])

    def test_get_connection_enables_foreign_keys(self) -> None:
        db_file = self.tmp_path / "database" / "data_compass.db"
        conn = get_connection(db_file)
        try:
            row = conn.execute("PRAGMA foreign_keys;").fetchone()
            self.assertEqual(row[0], 1)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
