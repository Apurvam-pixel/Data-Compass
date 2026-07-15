"""Logging bootstrap tests."""

from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

from data_compass.logging import configure_logging, get_logger, redact


class TestLogging(unittest.TestCase):
    def test_configure_logging_returns_named_logger(self) -> None:
        logger = configure_logging("DEBUG", force=True)
        self.assertEqual(logger.name, "data_compass")
        self.assertEqual(logger.level, logging.DEBUG)

    def test_configure_logging_creates_log_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace_root = Path(tmp) / "ws"
            workspace_root.mkdir()
            configure_logging("INFO", workspace_root=workspace_root, force=True)
            log_file = workspace_root / "logs" / "data_compass.log"
            logger = get_logger("test_logging")
            logger.info("hello from test")
            self.assertTrue(log_file.exists())

    def test_get_logger_namespaces_under_data_compass(self) -> None:
        logger = get_logger("storage.database")
        self.assertEqual(logger.name, "data_compass.storage.database")

    def test_redact_masks_middle(self) -> None:
        self.assertEqual(redact("supersecretvalue"), "su************ue")

    def test_redact_short_value_fully_masked(self) -> None:
        self.assertEqual(redact("abcd"), "****")


if __name__ == "__main__":
    unittest.main()
