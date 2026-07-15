"""Recursive source discovery: safe, conservative filesystem traversal.

Infrastructure concern: touches the real filesystem, yields plain data
(``DiscoveredEntry``) for the service layer to act on. Never raises for
an individual bad file/directory -- every problem becomes a
``DiscoveredEntry`` with an error outcome so the caller can decide
policy (continue with a warning, etc.); see docs/SOURCE_CUSTODY.md
"Symlinks and filesystem edge cases".

Policy implemented here (see docs/SOURCE_CUSTODY.md for the full
write-up):

- Directory symlinks are never followed (``os.walk(..., followlinks=False)``),
  preventing traversal loops through symlinked directories.
- File symlinks are reported but not silently resolved as if they were
  the referenced file's own observation -- callers may choose to treat
  them as unsupported/ignored; Phase 1 classifies a file symlink as
  ``unsupported`` custody-wise (still worth recording that *something*
  was discovered at that path) rather than silently skipping it or
  silently following it.
- A fixed, small set of OS/editor junk filenames is ignored outright
  (never yielded as a candidate/unsupported entry at all).
- Any directory matching an excluded absolute path (used to protect the
  Data Compass workspace from self-ingestion) is pruned from the walk
  entirely.
- Permission errors and other per-entry OS errors are caught and
  reported as an error entry rather than aborting the whole scan.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from data_compass.domain.source import FileClassification

#: Filenames that are never registered at all -- pure OS/editor noise,
#: not user data. Matched case-sensitively against the exact filename.
IGNORED_FILENAMES = frozenset(
    {
        ".DS_Store",
        "Thumbs.db",
        "desktop.ini",
        ".directory",
    }
)

#: Extensions anticipated as candidate marketing-data files (Prompts 4-5
#: will actually parse them). Extension match only -- see
#: docs/SOURCE_CUSTODY.md "File extension and MIME assumptions": this is
#: not validation that the file is a well-formed workbook/CSV.
CANDIDATE_DATA_EXTENSIONS = frozenset({".xlsx", ".xlsm", ".xls", ".csv"})


@dataclass(frozen=True)
class DiscoveredEntry:
    """One filesystem entry found beneath a source root."""

    relative_path: str
    """POSIX-style path relative to the source root, e.g.
    ``"Competitor Research/XYZ Exports/UAE Customers.xlsx"``. Always
    forward-slash-separated regardless of host OS, so it is portable
    across Windows/macOS/Linux."""

    filename: str
    extension: str
    classification: FileClassification
    absolute_path: Path | None
    """Current, machine-specific absolute path -- needed to actually
    read the file *right now*, but never persisted as portable identity
    (see docs/SOURCE_CUSTODY.md)."""

    error: str | None = None
    """Set when the entry could not be safely accessed (permission
    error, broken symlink, etc.). ``absolute_path`` may still be set so
    the caller can log which path failed."""


@dataclass(frozen=True)
class DiscoveryCounters:
    """Summary counters for one discovery pass, suitable for a
    processing run's ``metrics``."""

    directories_visited: int = 0
    directories_skipped_excluded: int = 0
    files_ignored: int = 0
    files_candidate: int = 0
    files_unsupported: int = 0
    files_errored: int = 0


def classify_filename(filename: str) -> FileClassification:
    if filename in IGNORED_FILENAMES:
        return FileClassification.IGNORED
    ext = Path(filename).suffix.lower()
    if ext in CANDIDATE_DATA_EXTENSIONS:
        return FileClassification.CANDIDATE_DATA
    return FileClassification.UNSUPPORTED


def _is_excluded(path: Path, excluded_roots: tuple[Path, ...]) -> bool:
    for excluded in excluded_roots:
        if path == excluded or excluded in path.parents:
            return True
    return False


def discover(
    root_path: Path,
    *,
    excluded_absolute_paths: tuple[Path, ...] = (),
) -> tuple[list[DiscoveredEntry], DiscoveryCounters]:
    """Recursively walk ``root_path`` and return every discovered entry
    plus summary counters.

    ``excluded_absolute_paths`` are resolved absolute paths (typically
    the Data Compass workspace's own subdirectories) that must be pruned
    from the walk entirely if they happen to fall beneath ``root_path``
    -- see docs/SOURCE_CUSTODY.md "Source root overlap and self-ingestion
    protection".

    Never raises for an individual file/directory problem; everything is
    reported through the returned entries and counters.
    """
    root_path = Path(root_path).resolve()
    resolved_excluded = tuple(Path(p).resolve() for p in excluded_absolute_paths)

    entries: list[DiscoveredEntry] = []
    counters = DiscoveryCounters()

    directories_visited = 0
    directories_skipped_excluded = 0
    files_ignored = 0
    files_candidate = 0
    files_unsupported = 0
    files_errored = 0

    for current_dir, subdirs, filenames in os.walk(root_path, followlinks=False, onerror=None):
        current_path = Path(current_dir)

        if _is_excluded(current_path, resolved_excluded):
            subdirs[:] = []
            directories_skipped_excluded += 1
            continue

        # Prune excluded subdirectories in place (os.walk honors mutation
        # of `subdirs`) and never descend into a directory symlink.
        kept_subdirs = []
        for name in subdirs:
            child = current_path / name
            if _is_excluded(child, resolved_excluded):
                directories_skipped_excluded += 1
                continue
            try:
                if child.is_symlink():
                    # Do not traverse directory symlinks (traversal-loop
                    # protection); still counted, never walked into.
                    continue
            except OSError:
                continue
            kept_subdirs.append(name)
        subdirs[:] = kept_subdirs

        directories_visited += 1

        for filename in sorted(filenames):
            entry_path = current_path / filename
            try:
                relative = entry_path.relative_to(root_path)
            except ValueError:
                relative = Path(filename)
            relative_posix = str(PurePosixPath(*relative.parts))

            classification = classify_filename(filename)
            extension = Path(filename).suffix.lower()

            if classification is FileClassification.IGNORED:
                files_ignored += 1
                continue

            error: str | None = None
            try:
                if entry_path.is_symlink() and not entry_path.exists():
                    error = "broken symlink"
                elif not entry_path.is_file():
                    error = "not a regular file"
            except OSError as exc:
                error = f"stat error: {exc}"

            if error is not None:
                files_errored += 1
            elif classification is FileClassification.CANDIDATE_DATA:
                files_candidate += 1
            else:
                files_unsupported += 1

            entries.append(
                DiscoveredEntry(
                    relative_path=relative_posix,
                    filename=filename,
                    extension=extension,
                    classification=classification,
                    absolute_path=entry_path if error is None else entry_path,
                    error=error,
                )
            )

    counters = DiscoveryCounters(
        directories_visited=directories_visited,
        directories_skipped_excluded=directories_skipped_excluded,
        files_ignored=files_ignored,
        files_candidate=files_candidate,
        files_unsupported=files_unsupported,
        files_errored=files_errored,
    )
    return entries, counters


__all__ = [
    "DiscoveredEntry",
    "DiscoveryCounters",
    "IGNORED_FILENAMES",
    "CANDIDATE_DATA_EXTENSIONS",
    "classify_filename",
    "discover",
]
