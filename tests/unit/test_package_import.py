"""Importability tests: the package and its subpackages must import
cleanly with no side effects that depend on a specific machine."""

from __future__ import annotations

import importlib


def test_top_level_package_imports() -> None:
    module = importlib.import_module("data_compass")
    assert hasattr(module, "__version__")
    assert isinstance(module.__version__, str)
    assert module.__version__


def test_all_subpackages_import() -> None:
    for name in [
        "data_compass.config",
        "data_compass.config.paths",
        "data_compass.config.settings",
        "data_compass.logging",
        "data_compass.exceptions",
        "data_compass.identifiers",
        "data_compass.storage",
        "data_compass.storage.database",
        "data_compass.cli",
        "data_compass.cli.main",
        "data_compass.domain",
        "data_compass.services",
        "data_compass.infra",
    ]:
        importlib.import_module(name)
