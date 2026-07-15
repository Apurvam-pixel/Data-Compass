"""Exception hierarchy tests."""

from __future__ import annotations

import unittest

from data_compass.exceptions import (
    ConfigurationError,
    DataCompassError,
    NotFoundError,
    StorageError,
    ValidationError,
    WorkspaceError,
)


class TestExceptionHierarchy(unittest.TestCase):
    def test_subclasses_derive_from_base(self) -> None:
        for exc_type in (
            ConfigurationError,
            WorkspaceError,
            StorageError,
            ValidationError,
            NotFoundError,
        ):
            with self.subTest(exc_type=exc_type):
                self.assertTrue(issubclass(exc_type, DataCompassError))

    def test_details_are_included_in_str(self) -> None:
        err = DataCompassError("something failed", details={"path": "/tmp/x"})
        self.assertIn("something failed", str(err))
        self.assertIn("/tmp/x", str(err))

    def test_message_without_details(self) -> None:
        err = DataCompassError("plain message")
        self.assertEqual(str(err), "plain message")


if __name__ == "__main__":
    unittest.main()
