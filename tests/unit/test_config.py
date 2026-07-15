"""Configuration loading and precedence tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from data_compass.config import load_config
from data_compass.config.settings import (
    ENV_APP_ENV,
    ENV_LOG_LEVEL,
    ENV_WORKSPACE_ROOT,
    default_workspace_root,
)
from data_compass.exceptions import ConfigurationError


class TestDefaultWorkspaceRoot(unittest.TestCase):
    def test_default_workspace_root_is_under_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()
            with mock.patch.object(Path, "home", return_value=fake_home):
                root = default_workspace_root()
            self.assertEqual(root, fake_home / "DataCompassWorkspace")


class TestLoadConfig(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_defaults(self) -> None:
        missing_config_file = self.tmp_path / "no-such-config.json"
        config = load_config(env={}, config_file=missing_config_file)
        self.assertEqual(config.log_level, "INFO")
        self.assertEqual(config.app_env, "development")
        self.assertEqual(config.source["workspace_root"], "default")

    def test_explicit_argument_wins(self) -> None:
        explicit_root = self.tmp_path / "explicit"
        env = {ENV_WORKSPACE_ROOT: str(self.tmp_path / "from-env")}
        config = load_config(
            workspace_root=explicit_root, env=env, config_file=self.tmp_path / "none.json"
        )
        self.assertEqual(config.workspace_root, explicit_root.resolve())
        self.assertEqual(config.source["workspace_root"], "argument")

    def test_env_var_used_when_no_argument(self) -> None:
        env_root = self.tmp_path / "from-env"
        env = {ENV_WORKSPACE_ROOT: str(env_root)}
        config = load_config(env=env, config_file=self.tmp_path / "none.json")
        self.assertEqual(config.workspace_root, env_root.resolve())
        self.assertEqual(config.source["workspace_root"], "environment")

    def test_reads_json_config_file(self) -> None:
        config_file = self.tmp_path / "config.json"
        file_root = self.tmp_path / "from-file"
        config_file.write_text(
            json.dumps({"workspace_root": str(file_root), "log_level": "DEBUG"}),
            encoding="utf-8",
        )
        config = load_config(env={}, config_file=config_file)
        self.assertEqual(config.workspace_root, file_root.resolve())
        self.assertEqual(config.log_level, "DEBUG")
        self.assertTrue(config.source["workspace_root"].startswith("config_file:"))

    def test_precedence_argument_beats_env_beats_file(self) -> None:
        config_file = self.tmp_path / "config.json"
        config_file.write_text(json.dumps({"log_level": "WARNING"}), encoding="utf-8")
        env = {ENV_LOG_LEVEL: "ERROR"}

        cfg_file_only = load_config(env={}, config_file=config_file)
        self.assertEqual(cfg_file_only.log_level, "WARNING")

        cfg_env = load_config(env=env, config_file=config_file)
        self.assertEqual(cfg_env.log_level, "ERROR")

        cfg_arg = load_config(log_level="DEBUG", env=env, config_file=config_file)
        self.assertEqual(cfg_arg.log_level, "DEBUG")

    def test_invalid_log_level_raises(self) -> None:
        with self.assertRaises(ConfigurationError):
            load_config(log_level="NOT_A_LEVEL", env={}, config_file=self.tmp_path / "none.json")

    def test_app_env_resolution(self) -> None:
        env = {ENV_APP_ENV: "testing"}
        config = load_config(env=env, config_file=self.tmp_path / "none.json")
        self.assertEqual(config.app_env, "testing")

    def test_malformed_config_file_raises(self) -> None:
        config_file = self.tmp_path / "bad.json"
        config_file.write_text("this is not valid json {", encoding="utf-8")
        with self.assertRaises(ConfigurationError):
            load_config(env={}, config_file=config_file)

    def test_config_file_must_be_json_object(self) -> None:
        config_file = self.tmp_path / "list.json"
        config_file.write_text("[1, 2, 3]", encoding="utf-8")
        with self.assertRaises(ConfigurationError):
            load_config(env={}, config_file=config_file)


if __name__ == "__main__":
    unittest.main()
