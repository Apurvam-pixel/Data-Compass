"""Data Compass CLI.

Proves the foundation works end-to-end: configuration resolution,
workspace directory initialization, logging setup, storage bootstrap
(Prompt 1), and processing-run lifecycle management plus database health
(Prompt 2). Does not implement any real marketing-data ingestion (that
begins in later Phase 1 prompts).

All commands that touch processing runs go through
``data_compass.services.RunService`` -- never storage/SQL directly (see
docs/ARCHITECTURE.md "Service/use-case boundary").

Usage:
    data-compass init                 # resolve config, create workspace dirs, bootstrap DB
    data-compass status               # report config, workspace, database, and run status (JSON)
    data-compass version              # report application version
    data-compass db health            # deeper database health/integrity report (JSON)
    data-compass run create --type T  # create a processing run
    data-compass run start ID
    data-compass run complete ID
    data-compass run fail ID --category C --code CODE --message MSG
    data-compass run cancel ID
    data-compass run list             # list recent runs (JSON)
    data-compass run show ID          # show a single run + its audit history (JSON)
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from data_compass import __version__
from data_compass.config import load_config
from data_compass.domain import FailureCategory, RunStatus
from data_compass.exceptions import DataCompassError
from data_compass.logging import configure_logging, get_logger
from data_compass.services import RunService
from data_compass.storage import bootstrap_database, database_health, database_status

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
    subparsers.add_parser(
        "status", help="Report configuration, workspace, database, and run status."
    )
    subparsers.add_parser("version", help="Report the application version.")

    db_parser = subparsers.add_parser("db", help="Database inspection commands.")
    db_sub = db_parser.add_subparsers(dest="db_command", required=True)
    db_sub.add_parser("health", help="Report database health/integrity status.")

    run_parser = subparsers.add_parser("run", help="Processing-run lifecycle commands.")
    run_sub = run_parser.add_subparsers(dest="run_command", required=True)

    run_create = run_sub.add_parser("create", help="Create a new processing run (PENDING).")
    run_create.add_argument(
        "--type", dest="run_type", required=True, help="Run type/operation name."
    )
    run_create.add_argument(
        "--context", default=None, help="JSON object of run context/parameters."
    )
    run_create.add_argument(
        "--parent-run-id", default=None, help="Optional parent run correlation."
    )

    run_start = run_sub.add_parser("start", help="Transition a run to RUNNING.")
    run_start.add_argument("run_id")

    run_complete = run_sub.add_parser("complete", help="Transition a run to COMPLETED.")
    run_complete.add_argument("run_id")
    run_complete.add_argument(
        "--summary", default=None, help="JSON object summarizing the run's result."
    )
    run_complete.add_argument(
        "--warnings",
        action="store_true",
        help="Mark as COMPLETED_WITH_WARNINGS instead of COMPLETED.",
    )

    run_fail = run_sub.add_parser("fail", help="Transition a run to FAILED.")
    run_fail.add_argument("run_id")
    run_fail.add_argument(
        "--category",
        required=True,
        choices=[c.value for c in FailureCategory],
        help="Failure category.",
    )
    run_fail.add_argument("--code", required=True, help="Safe, short failure code.")
    run_fail.add_argument(
        "--message", required=True, help="Safe, human-readable failure message."
    )

    run_cancel = run_sub.add_parser("cancel", help="Transition a run to CANCELLED.")
    run_cancel.add_argument("run_id")

    run_list = run_sub.add_parser("list", help="List recent processing runs.")
    run_list.add_argument("--status", default=None, choices=[s.value for s in RunStatus])
    run_list.add_argument("--type", dest="run_type", default=None)
    run_list.add_argument("--limit", type=int, default=50)

    run_show = run_sub.add_parser("show", help="Show a single run and its audit-event history.")
    run_show.add_argument("run_id")

    return parser


def _parse_json_object(raw: str | None, *, flag_name: str) -> dict[str, Any]:
    if raw is None:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DataCompassError(f"{flag_name} must be valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise DataCompassError(f"{flag_name} must be a JSON object.")
    return parsed


def _run_to_dict(run: Any) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "run_type": run.run_type,
        "status": run.status.value,
        "parent_run_id": run.parent_run_id,
        "created_at": run.created_at.isoformat(),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
        "context": run.context,
        "summary": run.summary,
        "metrics": run.metrics,
        "failure": (
            {
                "category": run.failure.category.value,
                "code": run.failure.code,
                "message": run.failure.message,
                "occurred_at": run.failure.occurred_at.isoformat(),
                "context": run.failure.context,
            }
            if run.failure
            else None
        ),
    }


def _event_to_dict(event: Any) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at.isoformat(),
        "run_id": event.run_id,
        "actor": event.actor,
        "payload": event.payload,
    }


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
    db_status = database_status(layout.database_file)

    run_summary: dict[str, int] | None = None
    if db_status.get("exists"):
        run_summary = RunService(layout.database_file).run_summary()

    report = {
        "app_version": __version__,
        "config": config.as_dict(),
        "config_source": config.source,
        "workspace_exists": layout.root.exists(),
        "database": db_status,
        "run_summary": run_summary,
    }
    print(json.dumps(report, indent=2, default=str))
    return 0


def cmd_db_health(workspace_root: str | None, log_level: str | None) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    print(json.dumps(database_health(layout.database_file), indent=2, default=str))
    return 0


def cmd_run_create(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    context = _parse_json_object(args.context, flag_name="--context")
    svc = RunService(config.workspace.database_file)
    run = svc.create_run(args.run_type, context=context, parent_run_id=args.parent_run_id)
    print(json.dumps(_run_to_dict(run), indent=2, default=str))
    return 0


def cmd_run_start(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    svc = RunService(config.workspace.database_file)
    run = svc.start_run(args.run_id)
    print(json.dumps(_run_to_dict(run), indent=2, default=str))
    return 0


def cmd_run_complete(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    summary = _parse_json_object(args.summary, flag_name="--summary")
    svc = RunService(config.workspace.database_file)
    run = svc.complete_run(args.run_id, summary=summary, with_warnings=args.warnings)
    print(json.dumps(_run_to_dict(run), indent=2, default=str))
    return 0


def cmd_run_fail(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    svc = RunService(config.workspace.database_file)
    run = svc.fail_run(
        args.run_id,
        category=FailureCategory(args.category),
        code=args.code,
        message=args.message,
    )
    print(json.dumps(_run_to_dict(run), indent=2, default=str))
    return 0


def cmd_run_cancel(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    svc = RunService(config.workspace.database_file)
    run = svc.cancel_run(args.run_id)
    print(json.dumps(_run_to_dict(run), indent=2, default=str))
    return 0


def cmd_run_list(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    svc = RunService(config.workspace.database_file)
    status = RunStatus(args.status) if args.status else None
    runs = svc.list_runs(status=status, run_type=args.run_type, limit=args.limit)
    print(json.dumps([_run_to_dict(r) for r in runs], indent=2, default=str))
    return 0


def cmd_run_show(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    svc = RunService(config.workspace.database_file)
    run = svc.get_run(args.run_id)
    history = svc.run_history(args.run_id)
    report = {
        "run": _run_to_dict(run),
        "audit_history": [_event_to_dict(e) for e in history],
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
        if args.command == "db":
            if args.db_command == "health":
                return cmd_db_health(args.workspace_root, args.log_level)
            parser.error(f"Unknown db command: {args.db_command}")
            return 2
        if args.command == "run":
            handlers = {
                "create": cmd_run_create,
                "start": cmd_run_start,
                "complete": cmd_run_complete,
                "fail": cmd_run_fail,
                "cancel": cmd_run_cancel,
                "list": cmd_run_list,
                "show": cmd_run_show,
            }
            handler = handlers.get(args.run_command)
            if handler is None:
                parser.error(f"Unknown run command: {args.run_command}")
                return 2
            return handler(args, args.workspace_root, args.log_level)
        parser.error(f"Unknown command: {args.command}")
        return 2
    except DataCompassError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
