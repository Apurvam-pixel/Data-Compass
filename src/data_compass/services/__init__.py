"""Service layer: orchestration/use-case logic.

Prompt 1 left this package empty. Prompt 2 introduced the first real
service, ``RunService``, the application-service boundary the CLI (and
any future caller) must go through to create and progress processing
runs -- never touching storage or SQL directly. Prompt 3 adds the
source-custody services: ``SourceRootService`` (registration/overlap
protection), ``SourceScanService`` (discovery/fingerprint/archive/
registry orchestration), and ``ManifestService`` (portable export).
Prompt 4 adds ``WorkbookProfilingService`` (structural profiling
orchestration) and ``ProfileExportService`` (portable structural-profile
export). See docs/ARCHITECTURE.md "Service/use-case boundary".
"""

from __future__ import annotations

from data_compass.services.manifest_service import ManifestService
from data_compass.services.profile_export_service import ProfileExportService
from data_compass.services.run_service import RunService
from data_compass.services.source_root_service import SourceRootService
from data_compass.services.source_scan_service import ScanResult, SourceScanService
from data_compass.services.workbook_profiling_service import (
    BatchProfilingResult,
    WorkbookProfilingService,
)

__all__ = [
    "RunService",
    "SourceRootService",
    "SourceScanService",
    "ScanResult",
    "ManifestService",
    "WorkbookProfilingService",
    "BatchProfilingResult",
    "ProfileExportService",
]
