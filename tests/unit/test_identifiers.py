"""Identifier and audit-timestamp utility tests."""

from __future__ import annotations

import unittest
from datetime import timezone

from data_compass.identifiers import deterministic_id, new_id, utcnow


class TestIdentifiers(unittest.TestCase):
    def test_new_id_is_unique_and_string(self) -> None:
        a, b = new_id(), new_id()
        self.assertIsInstance(a, str)
        self.assertNotEqual(a, b)

    def test_deterministic_id_is_stable(self) -> None:
        a = deterministic_id("path/to/file.xlsx", "12345")
        b = deterministic_id("path/to/file.xlsx", "12345")
        self.assertEqual(a, b)

    def test_deterministic_id_changes_with_input(self) -> None:
        a = deterministic_id("file-a.xlsx")
        b = deterministic_id("file-b.xlsx")
        self.assertNotEqual(a, b)

    def test_deterministic_id_respects_namespace(self) -> None:
        a = deterministic_id("same-content", namespace="ns-a")
        b = deterministic_id("same-content", namespace="ns-b")
        self.assertNotEqual(a, b)

    def test_utcnow_is_timezone_aware(self) -> None:
        now = utcnow()
        self.assertIsNotNone(now.tzinfo)
        self.assertEqual(now.tzinfo, timezone.utc)


if __name__ == "__main__":
    unittest.main()
