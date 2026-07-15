"""Portable application configuration.

Precedence (highest wins):

1. Explicit keyword arguments passed to :func:`load_config`.
2. Environment variables (``DATA_COMPASS_*``).
3. A config file, if present, at the path given by
   ``DATA_COMPASS_CONFIG_FILE`` or, failing that, the default location
   ``<app config dir>/config.json`` (see :func:`default_config_file`).
4. Built-in defaults.

Nothing here embeds a machine-specific absolute path. The only
machine-derived values are ``Path.home()`` (used to compute *default*
locations) and environment variables the user explicitly sets -- both of
which are inherently portable because they are recomputed on every machine
the code runs on.

The config file uses plain JSON rather than TOML. This is a deliberate
portability choice (see docs/DECISIONS.md): JSON is parsed by the Python
standard library on every supported version, so Data Compass has zero
required third-party runtime dependencies and can be installed and run on
a fresh machine with no package-index access at all.

Secrets are intentionally out of scope for this module. Phase 1 does not
require any secret to start the application. If a later prompt introduces
secrets (e.g. an AI provider API key), they must be loaded from environment
variables or a separate untracked secrets file -- never from
``config.json``, which is safe to keep under version control as a template.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from data_compass.config.paths import WorkspaceLayout
from data_compass.exceptions import ConfigurationError

ENV_WORKSPACE_ROOT = "DATA_COMPASS_WORKSPACE_ROOT"
ENV_CONFIG_FILE = "DATA_COMPASS_CONFIG_FILE"
ENV_LOG_LEVEL = "DATA_COMPASS_LOG_LEVEL"
ENV_APP_ENV = "DATA_COMPASS_APP_ENV"

_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}

DEFAULT_WORKSPACE_DIRNAME = "DataCompassWorkspace"
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_APP_ENV = "development"


def default_workspace_root() -> Path:
    """Compute the default workspace root for the current machine/user.

    Uses ``Path.home()`` rather than any hard-coded absolute path, so the
    default is always correct for whoever runs the application, on whatever
    machine or operating system. Users who want a different location (e.g.
    an external drive, a synced folder, a NAS mount) override it with
    ``DATA_COMPASS_WORKSPACE_ROOT`` or an explicit argument -- no source
    code change required.
    """
    return Path.home() / DEFAULT_WORKSPACE_DIRNAME


def default_config_dir() -> Path:
    """Default location for non-secret configuration file(s)."""
    return Path.home() / ".data_compass"


def default_config_file() -> Path:
    return default_config_dir() / "config.json"


@dataclass(frozen=True)
class AppConfig:
    """Resolved, validated Data Compass application configuration."""

    workspace_root: Path
    log_level: str = DEFAULT_LOG_LEVEL
    app_env: str = DEFAULT_APP_ENV
    source: dict[str, str] = field(default_factory=dict)

    @property
    def workspace(self) -> WorkspaceLayout:
        return WorkspaceLayout.from_root(self.workspace_root)

    def as_dict(self) -> dict[str, Any]:
        return {
            "workspace_root": str(self.workspace_root),
            "log_level": self.log_level,
            "app_env": self.app_env,
        }


def _read_config_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(
            f"Could not read config file at {path}",
            details={"path": str(path), "error": str(exc)},
        ) from exc
    if not isinstance(data, dict):
        raise ConfigurationError(
            f"Config file at {path} must contain a JSON object at the top level",
            details={"path": str(path)},
        )
    return data


def load_config(
    *,
    workspace_root: str | Path | None = None,
    log_level: str | None = None,
    app_env: str | None = None,
    config_file: str | Path | None = None,
    env: dict[str, str] | None = None,
) -> AppConfig:
    """Resolve application configuration from arguments, env vars, and file.

    ``env`` defaults to ``os.environ`` and is only overridable for tests, so
    tests never depend on (or pollute) the real process environment.
    """
    env_map = env if env is not None else os.environ

    if config_file is not None:
        resolved_config_file = Path(config_file)
    elif ENV_CONFIG_FILE in env_map:
        resolved_config_file = Path(env_map[ENV_CONFIG_FILE])
    else:
        resolved_config_file = default_config_file()

    file_values = _read_config_file(resolved_config_file)

    source: dict[str, str] = {}

    def resolve(
        explicit: str | None, env_var: str, file_key: str, default: str
    ) -> tuple[str, str]:
        if explicit is not None:
            return explicit, "argument"
        if env_var in env_map and env_map[env_var]:
            return env_map[env_var], "environment"
        if file_key in file_values:
            return str(file_values[file_key]), f"config_file:{resolved_config_file}"
        return default, "default"

    raw_workspace_root, ws_source = resolve(
        str(workspace_root) if workspace_root is not None else None,
        ENV_WORKSPACE_ROOT,
        "workspace_root",
        str(default_workspace_root()),
    )
    source["workspace_root"] = ws_source

    raw_log_level, log_source = resolve(
        log_level, ENV_LOG_LEVEL, "log_level", DEFAULT_LOG_LEVEL
    )
    source["log_level"] = log_source

    raw_app_env, env_source = resolve(
        app_env, ENV_APP_ENV, "app_env", DEFAULT_APP_ENV
    )
    source["app_env"] = env_source

    resolved_workspace_root = Path(raw_workspace_root).expanduser().resolve()
    normalized_log_level = raw_log_level.upper()

    if normalized_log_level not in _VALID_LOG_LEVELS:
        raise ConfigurationError(
            f"Invalid log level {raw_log_level!r}; must be one of {sorted(_VALID_LOG_LEVELS)}",
            details={"log_level": raw_log_level},
        )

    return AppConfig(
        workspace_root=resolved_workspace_root,
        log_level=normalized_log_level,
        app_env=raw_app_env,
        source=source,
    )


__all__ = [
    "AppConfig",
    "load_config",
    "default_workspace_root",
    "default_config_dir",
    "default_config_file",
    "ENV_WORKSPACE_ROOT",
    "ENV_CONFIG_FILE",
    "ENV_LOG_LEVEL",
    "ENV_APP_ENV",
]
