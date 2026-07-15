"""Service layer: orchestration/use-case logic.

Prompt 1 left this package empty. Prompt 2 introduces the first real
service, ``RunService``, which is the application-service boundary the
CLI (and any future caller) must go through to create and progress
processing runs -- never touching storage or SQL directly. See
docs/ARCHITECTURE.md "Service/use-case boundary".
"""

from __future__ import annotations

from data_compass.services.run_service import RunService

__all__ = ["RunService"]
