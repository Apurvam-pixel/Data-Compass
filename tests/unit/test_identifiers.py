"""Identifier and audit-timestamp utility tests."""

from __future__ import annotations

import unittest
from datetime import timezone

from data_compass.identifiers import deterministic_id, new_id, parse_utc_iso, utcnow, utcnow_iso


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


class TestTimestampRoundTrip(unittest.TestCase):
    def test_utcnow_iso_round_trips_through_parse_utc_iso(self) -> None:
        original = utcnow()
        serialized = original.isoformat()
        parsed = parse_utc_iso(serialized)
        self.assertEqual(parsed, original)

    def test_utcnow_iso_helper_round_trips(self) -> None:
        serialized = utcnow_iso()
        parsed = parse_utc_iso(serialized)
        self.assertEqual(parsed.isoformat(), serialized)

    def test_parse_utc_iso_accepts_z_suffix(self) -> None:
        parsed_offset = parse_utc_iso("2026-01-01T12:00:00+00:00")
        parsed_z = parse_utc_iso("2026-01-01T12:00:00Z")
        self.assertEqual(parsed_offset, parsed_z)

    def test_parse_utc_iso_rejects_naive_timestamp(self) -> None:
        with self.assertRaises(ValueError):
            parse_utc_iso("2026-01-01T12:00:00")

    def test_parse_utc_iso_normalizes_non_utc_offset_to_utc(self) -> None:
        parsed = parse_utc_iso("2026-01-01T12:00:00+05:30")
        self.assertEqual(parsed.tzinfo, timezone.utc)
        self.assertEqual(parsed.hour, 6)
        self.assertEqual(parsed.minute, 30)


if __name__ == "__main__":
    unittest.main()
