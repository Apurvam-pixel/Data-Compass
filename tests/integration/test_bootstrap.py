"""End-to-end bootstrap: config -> workspace -> logging -> storage."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from data_compass.config import load_config
from data_compass.logging import configure_logging
from data_compass.storage import bootstrap_database, database_status


class TestFullBootstrapFlow(unittest.TestCase):
    def test_full_bootstrap_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace_root = Path(tmp) / "DataCompassWorkspace"

            config = load_config(
                workspace_root=workspace_root, env={}, config_file=Path(tmp) / "none.json"
            )
            configure_logging(config.log_level, workspace_root=config.workspace_root)

            layout = config.workspace
            layout.ensure()

            conn = bootstrap_database(layout.database_file)
            conn.close()

            self.assertTrue(layout.root.exists())
            self.assertTrue(layout.logs.exists())
            status = database_status(layout.database_file)
            self.assertTrue(status["exists"])
            self.assertIn("0001_initial", status["applied_migrations"])


if __name__ == "__main__":
    unittest.main()
