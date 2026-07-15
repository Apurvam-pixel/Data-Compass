"""Workspace layout: the directories that make up a Data Compass workspace.

The workspace is deliberately separate from the application repository (see
docs/ARCHITECTURE.md section on portability). This module defines *what*
directories a workspace contains and how to safely create them; it never
assumes a particular machine, username, or drive letter.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WorkspaceLayout:
    """Resolved, absolute paths for every area of a Data Compass workspace.

    All paths are computed from a single ``root``. Nothing here reaches
    outside of ``root``. Moving ``root`` to a new machine and re-resolving
    a ``WorkspaceLayout`` from the new root reconstructs an identical
    layout, which is the basis of the portability/restore model.
    """

    root: Path
    source_archive: Path
    database: Path
    processing_state: Path
    quarantine: Path
    exports: Path
    backups: Path
    logs: Path
    temp: Path
    manifests: Path

    @classmethod
    def from_root(cls, root: Path) -> "WorkspaceLayout":
        root = Path(root).expanduser().resolve()
        return cls(
            root=root,
            source_archive=root / "source_archive",
            database=root / "database",
            processing_state=root / "processing_state",
            quarantine=root / "quarantine",
            exports=root / "exports",
            backups=root / "backups",
            logs=root / "logs",
            temp=root / "temp",
            manifests=root / "manifests",
        )

    def all_directories(self) -> tuple[Path, ...]:
        return (
            self.root,
            self.source_archive,
            self.database,
            self.processing_state,
            self.quarantine,
            self.exports,
            self.backups,
            self.logs,
            self.temp,
            self.manifests,
        )

    def ensure(self) -> None:
        """Create every workspace directory if it does not already exist.

        Idempotent and non-destructive: existing directories and their
        contents are left untouched. This is the only place allowed to
        create workspace directories, so future subsystems have one
        obvious call site to reason about.
        """
        for directory in self.all_directories():
            directory.mkdir(parents=True, exist_ok=True)

    @property
    def database_file(self) -> Path:
        return self.database / "data_compass.db"


__all__ = ["WorkspaceLayout"]
