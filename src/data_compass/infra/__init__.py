"""Infrastructure layer (placeholder for Phase 1 prompts 3+).

This package will hold concrete adapters: file system access, workbook
parsers, the SQLite repository implementations, backup/restore engines,
and (later) any external AI provider integration. Infrastructure code
should depend on domain/service abstractions, not the other way around.
"""

from __future__ import annotations
