"""Database health/status reporting tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.storage import bootstrap_database, database_health, latest_known_schema_version


class TestDatabaseHealth(unittest.TestCase):
    def test_health_before_bootstrap_reports_not_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            health = database_health(db_file)
            self.assertFalse(health["exists"])
            self.assertFalse(health["ready"])

    def test_health_after_bootstrap_reports_ready_and_up_to_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            bootstrap_database(db_file).close()
            health = database_health(db_file)
            self.assertTrue(health["exists"])
            self.assertTrue(health["ready"])
            self.assertTrue(health["up_to_date"])
            self.assertEqual(health["integrity_check"], "ok")
            self.assertEqual(health["foreign_key_violations"], 0)
            self.assertIn("0001_initial", health["applied_migrations"])
            self.assertIn("0002_processing_runs", health["applied_migrations"])
            self.assertIn("0003_source_registry", health["applied_migrations"])
            # Asserted dynamically against the bundled migration set (not a
            # hardcoded version string) so this test does not go stale every
            # time a later prompt adds another additive migration.
            self.assertEqual(health["schema_version"], latest_known_schema_version())

    def test_health_does_not_expose_workspace_info_contents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            bootstrap_database(db_file).close()
            health = database_health(db_file)
            self.assertNotIn("workspace_info", health)


if __name__ == "__main__":
    unittest.main()
