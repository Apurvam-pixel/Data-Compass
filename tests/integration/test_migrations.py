"""Schema migration policy tests: fresh install, Prompt 1 -> Prompt 2
upgrade, Prompt 2 -> Prompt 3 upgrade, and idempotence.

See docs/DECISIONS.md for the full migration/schema-evolution policy
this exercises.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.storage import applied_migrations, bootstrap_database, get_connection
from data_compass.storage.database import _migration_files, apply_migrations


class TestFreshDatabaseMigration(unittest.TestCase):
    def test_fresh_database_gets_all_bundled_migrations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = bootstrap_database(db_file)
            try:
                applied = applied_migrations(conn)
                expected = {version for version, _ in _migration_files()}
                self.assertEqual(applied, expected)
                self.assertIn("0001_initial", applied)
                self.assertIn("0002_processing_runs", applied)
                self.assertIn("0003_source_registry", applied)
            finally:
                conn.close()

    def test_fresh_database_has_processing_runs_and_audit_events_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = bootstrap_database(db_file)
            try:
                tables = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                self.assertIn("processing_runs", tables)
                self.assertIn("audit_events", tables)
                self.assertIn("schema_migrations", tables)
                self.assertIn("workspace_info", tables)
            finally:
                conn.close()

    def test_fresh_database_has_source_registry_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = bootstrap_database(db_file)
            try:
                tables = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                self.assertIn("source_roots", tables)
                self.assertIn("content_objects", tables)
                self.assertIn("source_observations", tables)
                self.assertIn("archive_objects", tables)
            finally:
                conn.close()

    def test_fresh_database_has_workbook_profiling_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = bootstrap_database(db_file)
            try:
                tables = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                self.assertIn("workbook_profiles", tables)
                self.assertIn("worksheet_profiles", tables)
                self.assertIn("profile_warnings", tables)
                self.assertIn("0004_workbook_profiles", applied_migrations(conn))
            finally:
                conn.close()


class TestPromptOneToPromptTwoUpgrade(unittest.TestCase):
    """Simulates a workspace created under Prompt 1 (only migration 0001
    applied) and verifies it upgrades safely and additively."""

    def test_prompt1_workspace_upgrades_to_prompt2_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = get_connection(db_file)
            try:
                # Simulate a Prompt-1-only workspace: apply *only* the first
                # bundled migration by hand, bypassing apply_migrations().
                migrations = _migration_files()
                first_version, first_sql = migrations[0]
                self.assertEqual(first_version, "0001_initial")

                conn.executescript(first_sql)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) "
                    "VALUES (?, ?, ?);",
                    (first_version, "2026-01-01T00:00:00+00:00", "simulated Prompt 1 state"),
                )
                conn.commit()

                # Sanity check: Prompt 2 tables do not exist yet.
                tables_before = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                self.assertNotIn("processing_runs", tables_before)

                # Now run the real upgrade path. Compare against every
                # migration bundled after 0001, not a hardcoded list --
                # this must keep passing as later prompts add more
                # migrations (see docs/DECISIONS.md schema-evolution
                # policy), rather than silently going stale like a
                # hardcoded version string would.
                newly_applied = apply_migrations(conn)
                expected_upgrade_path = [v for v, _ in _migration_files() if v != "0001_initial"]
                self.assertEqual(newly_applied, expected_upgrade_path)

                tables_after = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                self.assertIn("processing_runs", tables_after)
                self.assertIn("audit_events", tables_after)
                self.assertIn("source_roots", tables_after)

                # The original Prompt 1 tables and their data must survive
                # untouched -- additive migration, not a rewrite.
                self.assertIn("workspace_info", tables_after)
                applied = applied_migrations(conn)
                expected_all = {v for v, _ in _migration_files()}
                self.assertEqual(applied, expected_all)
            finally:
                conn.close()


class TestPromptThreeToPromptFourUpgrade(unittest.TestCase):
    """Simulates a workspace created under Prompt 3 (migrations 0001-0003
    applied, but not 0004) and verifies it upgrades safely and
    additively to include the workbook/worksheet structural-profiling
    tables, without touching any pre-existing source-custody data."""

    def test_prompt3_workspace_upgrades_to_prompt4_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = get_connection(db_file)
            try:
                migrations = _migration_files()
                versions_and_sql = migrations[:3]
                self.assertEqual(
                    [v for v, _ in versions_and_sql],
                    ["0001_initial", "0002_processing_runs", "0003_source_registry"],
                )

                for version, sql_text in versions_and_sql:
                    conn.executescript(sql_text)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at, description) "
                        "VALUES (?, ?, ?);",
                        (version, "2026-01-01T00:00:00+00:00", "simulated Prompt 3 state"),
                    )
                conn.commit()

                # Insert a real content object under the simulated Prompt-3
                # schema, to prove Prompt 3 data survives the Prompt 4
                # upgrade untouched (additive migration, never a rewrite).
                conn.execute(
                    "INSERT INTO content_objects "
                    "(content_id, algorithm, digest, size_bytes, first_seen_at) "
                    "VALUES (?, ?, ?, ?, ?);",
                    (
                        "simulated-content-id",
                        "sha256",
                        "deadbeef" * 8,
                        1234,
                        "2026-01-01T00:00:00+00:00",
                    ),
                )
                conn.commit()

                tables_before = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                self.assertNotIn("workbook_profiles", tables_before)
                self.assertNotIn("worksheet_profiles", tables_before)
                self.assertNotIn("profile_warnings", tables_before)

                newly_applied = apply_migrations(conn)
                self.assertEqual(newly_applied, ["0004_workbook_profiles"])

                tables_after = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                for table in ("workbook_profiles", "worksheet_profiles", "profile_warnings"):
                    self.assertIn(table, tables_after)

                # The pre-existing Prompt 3 content row must survive untouched.
                surviving_content = conn.execute(
                    "SELECT algorithm, size_bytes FROM content_objects WHERE content_id = ?;",
                    ("simulated-content-id",),
                ).fetchone()
                self.assertIsNotNone(surviving_content)
                self.assertEqual(surviving_content["algorithm"], "sha256")
                self.assertEqual(surviving_content["size_bytes"], 1234)

                applied = applied_migrations(conn)
                self.assertEqual(
                    applied,
                    {
                        "0001_initial",
                        "0002_processing_runs",
                        "0003_source_registry",
                        "0004_workbook_profiles",
                    },
                )
            finally:
                conn.close()


class TestPromptTwoToPromptThreeUpgrade(unittest.TestCase):
    """Simulates a workspace created under Prompt 2 (migrations 0001 and
    0002 applied, but not 0003) and verifies it upgrades safely and
    additively to include the source-custody registry tables."""

    def test_prompt2_workspace_upgrades_to_prompt3_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = get_connection(db_file)
            try:
                migrations = _migration_files()
                versions_and_sql = migrations[:2]
                self.assertEqual(
                    [v for v, _ in versions_and_sql],
                    ["0001_initial", "0002_processing_runs"],
                )

                for version, sql_text in versions_and_sql:
                    conn.executescript(sql_text)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at, description) "
                        "VALUES (?, ?, ?);",
                        (version, "2026-01-01T00:00:00+00:00", "simulated Prompt 2 state"),
                    )
                conn.commit()

                # Insert a real processing run under the simulated Prompt-2
                # schema, to prove Prompt 2 data survives the Prompt 3
                # upgrade untouched (additive migration, never a rewrite).
                conn.execute(
                    """
                    INSERT INTO processing_runs (
                        run_id, run_type, status, context_json, summary_json,
                        metrics_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        "simulated-run-id",
                        "legacy_op",
                        "completed",
                        "{}",
                        "{}",
                        "{}",
                        "2026-01-01T00:00:00+00:00",
                        "2026-01-01T00:00:00+00:00",
                    ),
                )
                conn.commit()

                tables_before = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                self.assertNotIn("source_roots", tables_before)
                self.assertNotIn("content_objects", tables_before)
                self.assertNotIn("source_observations", tables_before)
                self.assertNotIn("archive_objects", tables_before)

                newly_applied = apply_migrations(conn)
                expected_upgrade_path = [
                    v for v, _ in _migration_files()
                    if v not in ("0001_initial", "0002_processing_runs")
                ]
                self.assertEqual(newly_applied, expected_upgrade_path)

                tables_after = {
                    row["name"]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table';"
                    ).fetchall()
                }
                for table in (
                    "source_roots",
                    "content_objects",
                    "source_observations",
                    "archive_objects",
                ):
                    self.assertIn(table, tables_after)

                # The pre-existing Prompt 2 run row must survive untouched.
                surviving_run = conn.execute(
                    "SELECT run_type, status FROM processing_runs WHERE run_id = ?;",
                    ("simulated-run-id",),
                ).fetchone()
                self.assertIsNotNone(surviving_run)
                self.assertEqual(surviving_run["run_type"], "legacy_op")
                self.assertEqual(surviving_run["status"], "completed")

                applied = applied_migrations(conn)
                expected_all = {v for v, _ in _migration_files()}
                self.assertEqual(applied, expected_all)
            finally:
                conn.close()


class TestMigrationIdempotence(unittest.TestCase):
    def test_repeated_apply_migrations_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = get_connection(db_file)
            try:
                first_pass = apply_migrations(conn)
                self.assertTrue(len(first_pass) >= 1)

                second_pass = apply_migrations(conn)
                self.assertEqual(second_pass, [])

                third_pass = apply_migrations(conn)
                self.assertEqual(third_pass, [])
            finally:
                conn.close()

    def test_repeated_bootstrap_does_not_duplicate_workspace_info(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            bootstrap_database(db_file).close()
            bootstrap_database(db_file).close()
            bootstrap_database(db_file).close()

            conn = get_connection(db_file)
            try:
                count = conn.execute("SELECT COUNT(*) AS n FROM workspace_info;").fetchone()["n"]
                self.assertEqual(count, 1)
            finally:
                conn.close()


class TestMigrationHistoryInspectable(unittest.TestCase):
    def test_migration_history_has_ordered_readable_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "db" / "data_compass.db"
            conn = bootstrap_database(db_file)
            try:
                rows = conn.execute(
                    "SELECT version, applied_at, description "
                    "FROM schema_migrations ORDER BY version;"
                ).fetchall()
                versions = [row["version"] for row in rows]
                self.assertEqual(versions, sorted(versions))
                for row in rows:
                    self.assertTrue(row["applied_at"])
                    self.assertTrue(row["description"])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
