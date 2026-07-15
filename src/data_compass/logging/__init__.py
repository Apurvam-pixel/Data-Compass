"""Logging foundation for Data Compass.

Conventions:

- Console logging is always configured; it is the baseline for local runs
  and tests.
- When a workspace root is available, a rotating file handler is added that
  writes into ``<workspace>/logs/data_compass.log``. Logging must never fail
  application startup: if the log directory cannot be created, we fall back
  to console-only logging and record why.
- No secrets, credentials, or API keys may ever be logged. Callers are
  responsible for not passing secret values into log messages; this module
  provides a ``redact`` helper for the common case of partially masking a
  sensitive string.
- Log levels follow standard Python logging semantics. Default level is
  INFO. Use DEBUG for verbose diagnostic detail, WARNING for recoverable
  anomalies, ERROR for failures that abort an operation, and CRITICAL only
  for failures that make the application unusable.
- Do not swallow exceptions silently. If code catches an exception for a
  legitimate reason (e.g. optional feature detection), it must still log at
  an appropriate level explaining what happened and why it is safe to
  continue.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

_CONSOLE_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_configured = False


def configure_logging(
    level: str = "INFO",
    *,
    workspace_root: Path | None = None,
    force: bool = False,
) -> logging.Logger:
    """Configure the ``data_compass`` root logger.

    Idempotent by default: repeated calls without ``force=True`` will not
    duplicate handlers. Returns the configured logger.
    """
    global _configured

    logger = logging.getLogger("data_compass")

    if _configured and not force:
        logger.setLevel(level.upper())
        return logger

    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)
    logger.setLevel(level.upper())
    logger.propagate = False

    formatter = logging.Formatter(_CONSOLE_FORMAT, datefmt=_DATE_FORMAT)

    console_handler = logging.StreamHandler(stream=sys.stderr)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    if workspace_root is not None:
        try:
            log_dir = Path(workspace_root) / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = logging.handlers.RotatingFileHandler(
                log_dir / "data_compass.log",
                maxBytes=5_000_000,
                backupCount=5,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except OSError as exc:
            logger.warning(
                "Could not initialize file logging under workspace; "
                "continuing with console logging only: %s",
                exc,
            )

    _configured = True
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the ``data_compass`` namespace.

    Does not implicitly configure logging; callers should ensure
    ``configure_logging`` has run during application bootstrap. If it has
    not, Python's logging defaults apply (messages propagate to the root
    logger with WARNING level).
    """
    if not name.startswith("data_compass"):
        name = f"data_compass.{name}"
    return logging.getLogger(name)


def redact(value: str, *, keep: int = 2) -> str:
    """Partially mask a sensitive string for safe logging.

    Keeps the first/last ``keep`` characters and masks the rest. Intended
    for incidental display (e.g. confirming *which* credential was loaded)
    and never for storing secrets in logs.
    """
    if len(value) <= keep * 2:
        return "*" * len(value)
    return f"{value[:keep]}{'*' * (len(value) - keep * 2)}{value[-keep:]}"


__all__ = ["configure_logging", "get_logger", "redact"]
