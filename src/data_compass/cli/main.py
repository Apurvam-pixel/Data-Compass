"""Data Compass CLI.

Proves the foundation works end-to-end: configuration resolution,
workspace directory initialization, logging setup, storage bootstrap
(Prompt 1), processing-run lifecycle management plus database health
(Prompt 2), source discovery / immutable archive / file registry
(Prompt 3), and workbook structural profiling (Prompt 4). Does not
implement any business-semantic ingestion (that begins in later Phase 1
prompts) and never executes macros/formulas/external links -- profiling
only ever describes structural shape (see docs/WORKBOOK_PROFILING.md).

All commands go through the service layer
(``data_compass.services.RunService`` / ``SourceRootService`` /
``SourceScanService`` / ``ManifestService`` / ``WorkbookProfilingService``
/ ``ProfileExportService``) -- never storage/SQL directly (see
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

    data-compass source-root register --label L --path P
    data-compass source-root list [--active-only]
    data-compass source-root show ID
    data-compass source-root deactivate ID
    data-compass source-root reactivate ID

    data-compass scan --source-root ID [--no-archive]

    data-compass registry list --source-root ID [--history] [--limit N]
    data-compass registry show OBSERVATION_ID
    data-compass registry duplicates [--limit N]

    data-compass archive list [--status S]
    data-compass archive verify --content-id ID

    data-compass manifest export --output PATH [--include-machine-paths]
                                  [--source-root ID] [--history]

    data-compass profile content --content-id ID
    data-compass profile pending [--limit N]
    data-compass profile list [--status S] [--limit N]
    data-compass profile show WORKBOOK_PROFILE_ID
    data-compass profile worksheets WORKBOOK_PROFILE_ID
    data-compass profile warnings WORKBOOK_PROFILE_ID
    data-compass profile export --output PATH [--status S]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from data_compass import __version__
from data_compass.config import load_config
from data_compass.domain import ArchiveStatus, FailureCategory, ProfileStatus, RunStatus
from data_compass.exceptions import DataCompassError
from data_compass.infra.archive_store import verify_archive_object
from data_compass.logging import configure_logging, get_logger
from data_compass.services import (
    ManifestService,
    ProfileExportService,
    RunService,
    SourceRootService,
    SourceScanService,
    WorkbookProfilingService,
)
from data_compass.storage import (
    ArchiveObjectRepository,
    ContentObjectRepository,
    ProfileWarningRepository,
    SourceObservationRepository,
    WorksheetProfileRepository,
    bootstrap_database,
    database_health,
    database_status,
    get_connection,
)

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

    _build_run_parser(subparsers)
    _build_source_root_parser(subparsers)
    _build_scan_parser(subparsers)
    _build_registry_parser(subparsers)
    _build_archive_parser(subparsers)
    _build_manifest_parser(subparsers)
    _build_profile_parser(subparsers)

    return parser


def _build_run_parser(subparsers: Any) -> None:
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


def _build_source_root_parser(subparsers: Any) -> None:
    sr_parser = subparsers.add_parser("source-root", help="Source-root registration commands.")
    sr_sub = sr_parser.add_subparsers(dest="source_root_command", required=True)

    sr_register = sr_sub.add_parser("register", help="Register a new source root.")
    sr_register.add_argument("--label", required=True, help="Human-readable, unique label.")
    sr_register.add_argument("--path", required=True, help="Filesystem path to register.")
    sr_register.add_argument(
        "--metadata", default=None, help="JSON object of safe descriptive metadata."
    )

    sr_list = sr_sub.add_parser("list", help="List registered source roots.")
    sr_list.add_argument("--active-only", action="store_true")
    sr_list.add_argument("--limit", type=int, default=100)

    sr_show = sr_sub.add_parser("show", help="Show a single source root.")
    sr_show.add_argument("source_root_id")

    sr_deactivate = sr_sub.add_parser("deactivate", help="Deactivate a source root.")
    sr_deactivate.add_argument("source_root_id")

    sr_reactivate = sr_sub.add_parser("reactivate", help="Reactivate a source root.")
    sr_reactivate.add_argument("source_root_id")


def _build_scan_parser(subparsers: Any) -> None:
    scan_parser = subparsers.add_parser(
        "scan", help="Scan a registered source root: discover, fingerprint, archive, register."
    )
    scan_parser.add_argument("--source-root", dest="source_root_id", required=True)
    scan_parser.add_argument(
        "--no-archive",
        action="store_true",
        help="Discover/fingerprint/register but do not copy files into the archive.",
    )


def _build_registry_parser(subparsers: Any) -> None:
    registry_parser = subparsers.add_parser("registry", help="Source-registry inspection.")
    registry_sub = registry_parser.add_subparsers(dest="registry_command", required=True)

    registry_list = registry_sub.add_parser(
        "list", help="List source observations for a source root."
    )
    registry_list.add_argument("--source-root", dest="source_root_id", required=True)
    registry_list.add_argument(
        "--history",
        action="store_true",
        help="Include historical (superseded) observations, not just current ones.",
    )
    registry_list.add_argument("--limit", type=int, default=100)

    registry_show = registry_sub.add_parser("show", help="Show a single source observation.")
    registry_show.add_argument("observation_id")

    registry_duplicates = registry_sub.add_parser(
        "duplicates", help="List content currently observed at more than one location."
    )
    registry_duplicates.add_argument("--limit", type=int, default=100)


def _build_archive_parser(subparsers: Any) -> None:
    archive_parser = subparsers.add_parser(
        "archive", help="Archive object inspection/verification."
    )
    archive_sub = archive_parser.add_subparsers(dest="archive_command", required=True)

    archive_list = archive_sub.add_parser("list", help="List archive objects.")
    archive_list.add_argument(
        "--status", default=None, choices=[s.value for s in ArchiveStatus]
    )
    archive_list.add_argument("--limit", type=int, default=100)

    archive_verify = archive_sub.add_parser(
        "verify", help="Re-verify one archived object's fingerprint against its record."
    )
    archive_verify.add_argument("--content-id", dest="content_id", required=True)


def _build_manifest_parser(subparsers: Any) -> None:
    manifest_parser = subparsers.add_parser("manifest", help="Portable source manifest export.")
    manifest_sub = manifest_parser.add_subparsers(dest="manifest_command", required=True)

    manifest_export = manifest_sub.add_parser("export", help="Export the source manifest as JSON.")
    manifest_export.add_argument("--output", required=True, help="Destination JSON file path.")
    manifest_export.add_argument(
        "--include-machine-paths",
        action="store_true",
        help="Include this machine's current source-root access paths (not portable).",
    )
    manifest_export.add_argument(
        "--source-root", dest="source_root_id", default=None, help="Scope to one source root."
    )
    manifest_export.add_argument(
        "--history",
        action="store_true",
        help="Include historical (superseded) observations, not just current ones.",
    )


def _build_profile_parser(subparsers: Any) -> None:
    profile_parser = subparsers.add_parser(
        "profile", help="Workbook structural profiling commands (Prompt 4)."
    )
    profile_sub = profile_parser.add_subparsers(dest="profile_command", required=True)

    profile_content = profile_sub.add_parser(
        "content", help="Structurally profile a single archived content object."
    )
    profile_content.add_argument("--content-id", dest="content_id", required=True)

    profile_pending = profile_sub.add_parser(
        "pending", help="Profile a bounded batch of not-yet-profiled archived content."
    )
    profile_pending.add_argument("--limit", type=int, default=50)

    profile_list = profile_sub.add_parser("list", help="List workbook profiles.")
    profile_list.add_argument("--status", default=None, choices=[s.value for s in ProfileStatus])
    profile_list.add_argument("--limit", type=int, default=100)

    profile_show = profile_sub.add_parser(
        "show", help="Show a single workbook profile, its worksheets, and its warnings."
    )
    profile_show.add_argument("workbook_profile_id")

    profile_worksheets = profile_sub.add_parser(
        "worksheets", help="List worksheet profiles for a workbook profile."
    )
    profile_worksheets.add_argument("workbook_profile_id")

    profile_warnings = profile_sub.add_parser(
        "warnings", help="List diagnostic warnings for a workbook profile."
    )
    profile_warnings.add_argument("workbook_profile_id")

    profile_export = profile_sub.add_parser(
        "export", help="Export the portable structural-profile registry as JSON."
    )
    profile_export.add_argument("--output", required=True, help="Destination JSON file path.")
    profile_export.add_argument(
        "--status", default=None, choices=[s.value for s in ProfileStatus]
    )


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


def _source_root_to_dict(root: Any) -> dict[str, Any]:
    return {
        "source_root_id": root.source_root_id,
        "label": root.label,
        "root_path": root.root_path,
        "created_at": root.created_at.isoformat(),
        "active": root.active,
        "metadata": root.metadata,
    }


def _observation_to_dict(obs: Any) -> dict[str, Any]:
    return {
        "observation_id": obs.observation_id,
        "source_root_id": obs.source_root_id,
        "relative_path": obs.relative_path,
        "filename": obs.filename,
        "extension": obs.extension,
        "file_classification": obs.file_classification.value,
        "content_id": obs.content_id,
        "observed_size_bytes": obs.observed_size_bytes,
        "observed_mtime": obs.observed_mtime.isoformat() if obs.observed_mtime else None,
        "discovery_run_id": obs.discovery_run_id,
        "discovered_at": obs.discovered_at.isoformat(),
        "last_confirmed_at": obs.last_confirmed_at.isoformat(),
        "last_confirmed_run_id": obs.last_confirmed_run_id,
        "outcome": obs.outcome.value,
        "is_current": obs.is_current,
        "failure_category": obs.failure_category,
        "failure_code": obs.failure_code,
        "failure_message": obs.failure_message,
    }


def _archive_object_to_dict(archive: Any) -> dict[str, Any]:
    return {
        "archive_id": archive.archive_id,
        "content_id": archive.content_id,
        "archive_relative_path": archive.archive_relative_path,
        "algorithm": archive.algorithm,
        "digest": archive.digest,
        "size_bytes": archive.size_bytes,
        "status": archive.status.value,
        "archived_at": archive.archived_at.isoformat(),
        "last_verified_at": (
            archive.last_verified_at.isoformat() if archive.last_verified_at else None
        ),
    }


def _workbook_profile_to_dict(profile: Any) -> dict[str, Any]:
    return {
        "workbook_profile_id": profile.workbook_profile_id,
        "content_id": profile.content_id,
        "profiler_name": profile.profiler_name,
        "profiler_version": profile.profiler_version,
        "declared_extension": profile.declared_extension,
        "detected_format": profile.detected_format.value,
        "extension_format_agree": profile.extension_format_agree,
        "status": profile.status.value,
        "reader_backend": profile.reader_backend,
        "sheet_count": profile.sheet_count,
        "visible_sheet_count": profile.visible_sheet_count,
        "hidden_sheet_count": profile.hidden_sheet_count,
        "very_hidden_sheet_count": profile.very_hidden_sheet_count,
        "defined_name_count": profile.defined_name_count,
        "external_link_count": profile.external_link_count,
        "has_macros": profile.has_macros,
        "workbook_protected": profile.workbook_protected,
        "calc_mode": profile.calc_mode,
        "date_system": profile.date_system,
        "warning_count": profile.warning_count,
        "error_count": profile.error_count,
        "profiling_run_id": profile.profiling_run_id,
        "profiled_at": profile.profiled_at.isoformat(),
        "metadata": profile.metadata,
    }


def _worksheet_profile_to_dict(sheet: Any) -> dict[str, Any]:
    return {
        "worksheet_profile_id": sheet.worksheet_profile_id,
        "workbook_profile_id": sheet.workbook_profile_id,
        "sheet_index": sheet.sheet_index,
        "sheet_name": sheet.sheet_name,
        "visibility": sheet.visibility.value,
        "internal_sheet_ref": sheet.internal_sheet_ref,
        "reported_dimension": sheet.reported_dimension,
        "reported_max_row": sheet.reported_max_row,
        "reported_max_column": sheet.reported_max_column,
        "observed_max_row": sheet.observed_max_row,
        "observed_max_column": sheet.observed_max_column,
        "is_empty": sheet.is_empty,
        "non_empty_cell_count": sheet.non_empty_cell_count,
        "populated_row_count": sheet.populated_row_count,
        "merged_range_count": sheet.merged_range_count,
        "formula_cell_count": sheet.formula_cell_count,
        "hyperlink_count": sheet.hyperlink_count,
        "comment_count": sheet.comment_count,
        "hidden_row_count": sheet.hidden_row_count,
        "hidden_column_count": sheet.hidden_column_count,
        "warning_count": sheet.warning_count,
        "is_complete": sheet.is_complete,
    }


def _profile_warning_to_dict(warning: Any) -> dict[str, Any]:
    return {
        "warning_id": warning.warning_id,
        "workbook_profile_id": warning.workbook_profile_id,
        "worksheet_profile_id": warning.worksheet_profile_id,
        "code": warning.code,
        "message": warning.message,
        "context": warning.context,
        "occurred_at": warning.occurred_at.isoformat(),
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


def cmd_source_root_register(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    layout = config.workspace
    layout.ensure()
    bootstrap_database(layout.database_file).close()
    metadata = _parse_json_object(args.metadata, flag_name="--metadata")
    svc = SourceRootService(layout.database_file, layout.root)
    root = svc.register(label=args.label, root_path=args.path, metadata=metadata)
    print(json.dumps(_source_root_to_dict(root), indent=2, default=str))
    return 0


def cmd_source_root_list(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    svc = SourceRootService(layout.database_file, layout.root)
    roots = svc.list(active_only=args.active_only, limit=args.limit)
    print(json.dumps([_source_root_to_dict(r) for r in roots], indent=2, default=str))
    return 0


def cmd_source_root_show(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    svc = SourceRootService(layout.database_file, layout.root)
    root = svc.get(args.source_root_id)
    print(json.dumps(_source_root_to_dict(root), indent=2, default=str))
    return 0


def cmd_source_root_deactivate(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    layout = config.workspace
    svc = SourceRootService(layout.database_file, layout.root)
    root = svc.deactivate(args.source_root_id)
    print(json.dumps(_source_root_to_dict(root), indent=2, default=str))
    return 0


def cmd_source_root_reactivate(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    layout = config.workspace
    svc = SourceRootService(layout.database_file, layout.root)
    root = svc.reactivate(args.source_root_id)
    print(json.dumps(_source_root_to_dict(root), indent=2, default=str))
    return 0


def cmd_scan(args: argparse.Namespace, workspace_root: str | None, log_level: str | None) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    layout = config.workspace
    svc = SourceScanService(layout.database_file, layout)
    result = svc.scan(args.source_root_id, archive=not args.no_archive)
    print(
        json.dumps(
            {
                "run_id": result.run_id,
                "source_root_id": result.source_root_id,
                "status": result.status.value,
                "counters": result.counters,
            },
            indent=2,
            default=str,
        )
    )
    return 0


def cmd_registry_list(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    conn = get_connection(layout.database_file)
    try:
        repo = SourceObservationRepository()
        observations = repo.list_by_root(
            conn,
            args.source_root_id,
            current_only=not args.history,
            limit=args.limit,
        )
        print(json.dumps([_observation_to_dict(o) for o in observations], indent=2, default=str))
    finally:
        conn.close()
    return 0


def cmd_registry_show(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    conn = get_connection(layout.database_file)
    try:
        repo = SourceObservationRepository()
        observation = repo.require(conn, args.observation_id)
        print(json.dumps(_observation_to_dict(observation), indent=2, default=str))
    finally:
        conn.close()
    return 0


def cmd_registry_duplicates(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    conn = get_connection(layout.database_file)
    try:
        obs_repo = SourceObservationRepository()
        content_repo = ContentObjectRepository()
        duplicates = obs_repo.find_duplicate_content_ids(conn, limit=args.limit)
        report = []
        for content_id, count in duplicates:
            content = content_repo.require(conn, content_id)
            locations = obs_repo.list_by_content_id(conn, content_id)
            report.append(
                {
                    "content_id": content_id,
                    "algorithm": content.algorithm,
                    "digest": content.digest,
                    "size_bytes": content.size_bytes,
                    "observation_count": count,
                    "locations": [
                        {"source_root_id": o.source_root_id, "relative_path": o.relative_path}
                        for o in locations
                        if o.is_current
                    ],
                }
            )
        print(json.dumps(report, indent=2, default=str))
    finally:
        conn.close()
    return 0


def cmd_archive_list(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    conn = get_connection(layout.database_file)
    try:
        repo = ArchiveObjectRepository()
        status = ArchiveStatus(args.status) if args.status else None
        archives = repo.list(conn, status=status, limit=args.limit)
        print(json.dumps([_archive_object_to_dict(a) for a in archives], indent=2, default=str))
    finally:
        conn.close()
    return 0


def cmd_archive_verify(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    layout = config.workspace
    conn = get_connection(layout.database_file)
    try:
        archive_repo = ArchiveObjectRepository()
        archive = archive_repo.get_by_content_id(conn, args.content_id)
        if archive is None:
            raise DataCompassError(
                f"No archive object found for content_id={args.content_id!r}."
            )

        absolute_path = layout.source_archive / archive.archive_relative_path
        ok, detail = verify_archive_object(
            absolute_path,
            expected_algorithm=archive.algorithm,
            expected_digest=archive.digest,
            expected_size=archive.size_bytes,
            recompute=True,
        )
        new_status = ArchiveStatus.VERIFIED if ok else ArchiveStatus.CORRUPT
        if not absolute_path.exists():
            new_status = ArchiveStatus.MISSING

        from data_compass.identifiers import utcnow_iso

        with conn:
            archive_repo.update_status(
                conn, archive.archive_id, status=new_status, last_verified_at=utcnow_iso()
            )
        print(
            json.dumps(
                {
                    "archive_id": archive.archive_id,
                    "content_id": archive.content_id,
                    "verified": ok,
                    "detail": detail,
                    "status": new_status.value,
                },
                indent=2,
                default=str,
            )
        )
    finally:
        conn.close()
    return 0


def cmd_manifest_export(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    svc = ManifestService(layout.database_file)
    destination = svc.export_to_file(
        Path(args.output),
        include_machine_paths=args.include_machine_paths,
        current_observations_only=not args.history,
        source_root_id=args.source_root_id,
    )
    print(f"Manifest exported to {destination}")
    return 0


def cmd_profile_content(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    layout = config.workspace
    svc = WorkbookProfilingService(layout.database_file, layout)
    profile = svc.profile_content(args.content_id)
    print(json.dumps(_workbook_profile_to_dict(profile), indent=2, default=str))
    return 0


def cmd_profile_pending(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=config.workspace_root)
    layout = config.workspace
    svc = WorkbookProfilingService(layout.database_file, layout)
    result = svc.profile_pending(limit=args.limit)
    print(
        json.dumps(
            {
                "run_id": result.run_id,
                "counters": result.counters,
                "workbook_profile_ids": list(result.workbook_profile_ids),
            },
            indent=2,
            default=str,
        )
    )
    return 0


def cmd_profile_list(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    svc = WorkbookProfilingService(layout.database_file, layout)
    status = ProfileStatus(args.status) if args.status else None
    profiles = svc.list_profiles(status=status, limit=args.limit)
    print(json.dumps([_workbook_profile_to_dict(p) for p in profiles], indent=2, default=str))
    return 0


def cmd_profile_show(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    svc = WorkbookProfilingService(layout.database_file, layout)
    profile = svc.get_profile(args.workbook_profile_id)
    worksheets = svc.list_worksheets(args.workbook_profile_id)
    warnings = svc.list_warnings(args.workbook_profile_id)
    report = {
        "workbook_profile": _workbook_profile_to_dict(profile),
        "worksheets": [_worksheet_profile_to_dict(s) for s in worksheets],
        "warnings": [_profile_warning_to_dict(w) for w in warnings],
    }
    print(json.dumps(report, indent=2, default=str))
    return 0


def cmd_profile_worksheets(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    conn = get_connection(layout.database_file)
    try:
        repo = WorksheetProfileRepository()
        sheets = repo.list_by_workbook(conn, args.workbook_profile_id)
        print(json.dumps([_worksheet_profile_to_dict(s) for s in sheets], indent=2, default=str))
    finally:
        conn.close()
    return 0


def cmd_profile_warnings(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    conn = get_connection(layout.database_file)
    try:
        repo = ProfileWarningRepository()
        warnings = repo.list_by_workbook(conn, args.workbook_profile_id)
        print(json.dumps([_profile_warning_to_dict(w) for w in warnings], indent=2, default=str))
    finally:
        conn.close()
    return 0


def cmd_profile_export(
    args: argparse.Namespace, workspace_root: str | None, log_level: str | None
) -> int:
    config = load_config(workspace_root=workspace_root, log_level=log_level)
    configure_logging(config.log_level, workspace_root=None)
    layout = config.workspace
    svc = ProfileExportService(layout.database_file)
    destination = svc.export_to_file(Path(args.output), status=args.status)
    print(f"Profile export written to {destination}")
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
        if args.command == "source-root":
            handlers = {
                "register": cmd_source_root_register,
                "list": cmd_source_root_list,
                "show": cmd_source_root_show,
                "deactivate": cmd_source_root_deactivate,
                "reactivate": cmd_source_root_reactivate,
            }
            handler = handlers.get(args.source_root_command)
            if handler is None:
                parser.error(f"Unknown source-root command: {args.source_root_command}")
                return 2
            return handler(args, args.workspace_root, args.log_level)
        if args.command == "scan":
            return cmd_scan(args, args.workspace_root, args.log_level)
        if args.command == "registry":
            handlers = {
                "list": cmd_registry_list,
                "show": cmd_registry_show,
                "duplicates": cmd_registry_duplicates,
            }
            handler = handlers.get(args.registry_command)
            if handler is None:
                parser.error(f"Unknown registry command: {args.registry_command}")
                return 2
            return handler(args, args.workspace_root, args.log_level)
        if args.command == "archive":
            handlers = {
                "list": cmd_archive_list,
                "verify": cmd_archive_verify,
            }
            handler = handlers.get(args.archive_command)
            if handler is None:
                parser.error(f"Unknown archive command: {args.archive_command}")
                return 2
            return handler(args, args.workspace_root, args.log_level)
        if args.command == "manifest":
            handlers = {
                "export": cmd_manifest_export,
            }
            handler = handlers.get(args.manifest_command)
            if handler is None:
                parser.error(f"Unknown manifest command: {args.manifest_command}")
                return 2
            return handler(args, args.workspace_root, args.log_level)
        if args.command == "profile":
            handlers = {
                "content": cmd_profile_content,
                "pending": cmd_profile_pending,
                "list": cmd_profile_list,
                "show": cmd_profile_show,
                "worksheets": cmd_profile_worksheets,
                "warnings": cmd_profile_warnings,
                "export": cmd_profile_export,
            }
            handler = handlers.get(args.profile_command)
            if handler is None:
                parser.error(f"Unknown profile command: {args.profile_command}")
                return 2
            return handler(args, args.workspace_root, args.log_level)
        parser.error(f"Unknown command: {args.command}")
        return 2
    except DataCompassError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
