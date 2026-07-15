"""Processing run domain model and lifecycle state machine tests."""

from __future__ import annotations

import unittest
from datetime import timezone

from data_compass.domain.runs import (
    TERMINAL_STATUSES,
    FailureCategory,
    FailureInfo,
    ProcessingRun,
    RunStatus,
    RunTransitionError,
    is_terminal,
    validate_transition,
)
from data_compass.identifiers import new_id, utcnow


def make_run(status: RunStatus = RunStatus.PENDING) -> ProcessingRun:
    now = utcnow()
    return ProcessingRun(run_id=new_id(), run_type="demo", status=status, created_at=now)


class TestTerminalStatuses(unittest.TestCase):
    def test_terminal_statuses_are_terminal(self) -> None:
        for status in TERMINAL_STATUSES:
            with self.subTest(status=status):
                self.assertTrue(is_terminal(status))

    def test_non_terminal_statuses(self) -> None:
        for status in (RunStatus.PENDING, RunStatus.RUNNING):
            with self.subTest(status=status):
                self.assertFalse(is_terminal(status))


class TestValidTransitions(unittest.TestCase):
    def test_pending_to_running(self) -> None:
        validate_transition(RunStatus.PENDING, RunStatus.RUNNING)

    def test_pending_to_cancelled(self) -> None:
        validate_transition(RunStatus.PENDING, RunStatus.CANCELLED)

    def test_running_to_each_terminal_status(self) -> None:
        for target in (
            RunStatus.COMPLETED,
            RunStatus.COMPLETED_WITH_WARNINGS,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
            RunStatus.INTERRUPTED,
        ):
            with self.subTest(target=target):
                validate_transition(RunStatus.RUNNING, target)


class TestInvalidTransitions(unittest.TestCase):
    def test_pending_to_completed_rejected(self) -> None:
        with self.assertRaises(RunTransitionError):
            validate_transition(RunStatus.PENDING, RunStatus.COMPLETED)

    def test_pending_to_failed_rejected(self) -> None:
        with self.assertRaises(RunTransitionError):
            validate_transition(RunStatus.PENDING, RunStatus.FAILED)

    def test_running_to_pending_rejected(self) -> None:
        with self.assertRaises(RunTransitionError):
            validate_transition(RunStatus.RUNNING, RunStatus.PENDING)

    def test_terminal_states_reject_all_transitions(self) -> None:
        for terminal in TERMINAL_STATUSES:
            for target in RunStatus:
                with self.subTest(terminal=terminal, target=target):
                    with self.assertRaises(RunTransitionError):
                        validate_transition(terminal, target)

    def test_transition_error_details_are_populated(self) -> None:
        try:
            validate_transition(RunStatus.COMPLETED, RunStatus.RUNNING)
            self.fail("expected RunTransitionError")
        except RunTransitionError as exc:
            self.assertEqual(exc.details["current_status"], "completed")
            self.assertEqual(exc.details["requested_status"], "running")
            self.assertEqual(exc.details["allowed_next_statuses"], [])


class TestProcessingRunWithTransition(unittest.TestCase):
    def test_with_transition_sets_started_at(self) -> None:
        run = make_run(RunStatus.PENDING)
        at = utcnow()
        started = run.with_transition(RunStatus.RUNNING, at=at)
        self.assertEqual(started.status, RunStatus.RUNNING)
        self.assertEqual(started.started_at, at)
        self.assertIsNone(started.completed_at)

    def test_with_transition_sets_completed_at_on_terminal(self) -> None:
        run = make_run(RunStatus.RUNNING)
        at = utcnow()
        completed = run.with_transition(RunStatus.COMPLETED, at=at)
        self.assertEqual(completed.completed_at, at)
        self.assertTrue(completed.is_terminal)

    def test_with_transition_merges_summary(self) -> None:
        run = make_run(RunStatus.RUNNING)
        completed = run.with_transition(
            RunStatus.COMPLETED, at=utcnow(), summary={"rows": 5}
        )
        self.assertEqual(completed.summary, {"rows": 5})

    def test_with_transition_rejects_invalid(self) -> None:
        run = make_run(RunStatus.PENDING)
        with self.assertRaises(RunTransitionError):
            run.with_transition(RunStatus.COMPLETED, at=utcnow())

    def test_with_transition_does_not_mutate_original(self) -> None:
        run = make_run(RunStatus.PENDING)
        run.with_transition(RunStatus.RUNNING, at=utcnow())
        self.assertEqual(run.status, RunStatus.PENDING)

    def test_repeated_completion_is_rejected_not_silently_ignored(self) -> None:
        run = make_run(RunStatus.RUNNING)
        completed = run.with_transition(RunStatus.COMPLETED, at=utcnow())
        with self.assertRaises(RunTransitionError):
            completed.with_transition(RunStatus.COMPLETED, at=utcnow())

    def test_failure_info_attached_on_failed_transition(self) -> None:
        run = make_run(RunStatus.RUNNING)
        failure = FailureInfo(
            category=FailureCategory.INTERNAL,
            code="E_BOOM",
            message="Something broke",
            occurred_at=utcnow(),
        )
        failed = run.with_transition(RunStatus.FAILED, at=utcnow(), failure=failure)
        self.assertEqual(failed.status, RunStatus.FAILED)
        self.assertIs(failed.failure, failure)


class TestFailureInfo(unittest.TestCase):
    def test_failure_info_is_timezone_aware(self) -> None:
        failure = FailureInfo(
            category=FailureCategory.VALIDATION,
            code="E_BAD_INPUT",
            message="bad input",
            occurred_at=utcnow(),
        )
        self.assertIsNotNone(failure.occurred_at.tzinfo)
        self.assertEqual(failure.occurred_at.tzinfo, timezone.utc)


if __name__ == "__main__":
    unittest.main()
