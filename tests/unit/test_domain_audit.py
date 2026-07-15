"""Audit-event domain model tests."""

from __future__ import annotations

import unittest

from data_compass.domain.audit import SYSTEM_ACTOR, AuditEvent, new_audit_event


class TestNewAuditEvent(unittest.TestCase):
    def test_default_actor_is_system(self) -> None:
        event = new_audit_event("run_created")
        self.assertEqual(event.actor, SYSTEM_ACTOR)

    def test_event_ids_are_unique(self) -> None:
        a = new_audit_event("run_created")
        b = new_audit_event("run_created")
        self.assertNotEqual(a.event_id, b.event_id)

    def test_payload_defaults_to_empty_dict(self) -> None:
        event = new_audit_event("run_created")
        self.assertEqual(event.payload, {})

    def test_custom_actor_and_payload_and_run_id(self) -> None:
        event = new_audit_event(
            "run_started", run_id="run-123", actor="operator", payload={"k": "v"}
        )
        self.assertEqual(event.run_id, "run-123")
        self.assertEqual(event.actor, "operator")
        self.assertEqual(event.payload, {"k": "v"})

    def test_occurred_at_is_timezone_aware(self) -> None:
        event = new_audit_event("run_created")
        self.assertIsNotNone(event.occurred_at.tzinfo)

    def test_audit_event_is_frozen(self) -> None:
        event = new_audit_event("run_created")
        with self.assertRaises(Exception):
            event.event_type = "mutated"  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
