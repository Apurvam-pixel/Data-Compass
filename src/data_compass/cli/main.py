"""Minimal Data Compass CLI bootstrap.

Proves the foundation works end-to-end: configuration resolution, workspace
directory initialization, logging setup, and a minimal storage bootstrap.
Does not implement any real marketing-data ingestion (that begins in later
Phase 1 prompts).

Usage:
    data-compass init      # resolve config, create workspace dirs, bootstrap DB
    data-compass status    # report config, workspace, and database status
    data-compass version   # report application version
"""

from __future__ import annotations

import argparse
import json
import sys

from data_compass import __version__
from data_compass.config import load_config
from data_compass.exceptions import DataCompassError
from data_compass.logging import configure_logging, get_logger
from data_compass.storage import bootstrap_database, database_status

logger = get_logger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="data-compass",
        description="Data Compass Phase 1 foundation CLI.",
    )
    parser.add_argument(
        "--workspace-root",
        default=None,
        help="Override the workspace root (else DATA_COMPASS_WORKSPACE_ROOT or default).",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        help="Override the log level (else DATA_COMPASS_LOG_LEVEL or INFO).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("init", help="Initialize the workspace and database.")
    subparsers.add_parser("status", help="Report configuration and workspace status.")
    subparsers.add_parser("version", help="Report the application version.")

    return parser


def cmd_version() -> int:
    print(f"Data Compass {__version__}")
    return 0


def cmd_init(workspace_root: str | None, log_level: str | None) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)

    logger.info("Initializing Data Compass workspace at %s", config.workspace_root)
    layout = config.workspace
    layout.ensure()
    bootstrap_database(layout.database_file).close()

    print("Data Compass workspace initialized.")
    print(f"  workspace_root: {config.workspace_root}")
    print(f"  database:       {layout.database_file}")
    return 0


def cmd_status(workspace_root: str | None, log_level: str | None) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)

    layout = config.workspace
    report = {
        "app_version": __version__,
        "config": config.as_dict(),
        "config_source": config.source,
        "workspace_exists": layout.root.exists(),
        "database": database_status(layout.database_file),
    }
    print(json.dumps(report, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "version":
            return cmd_version()
        if args.command == "init":
            return cmd_init(args.workspace_root, args.log_level)
        if args.command == "status":
            return cmd_status(args.workspace_root, args.log_level)
        parser.error(f"Unknown command: {args.command}")
        return 2
    except DataCompassError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
