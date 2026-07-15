# Source Custody Model (Prompt 3)

This document describes the Source Archive and File Registry subsystem:
how Data Compass discovers, fingerprints, archives, and durably registers
source files, before any attempt is made to understand what is *inside*
them (workbook parsing begins in Prompt 4). It is the authoritative
write-up referenced from code docstrings throughout
`data_compass.domain.source`, `data_compass.infra.discovery`,
`data_compass.infra.fingerprint`, `data_compass.infra.archive_store`, and
`data_compass.services.source_root_service` /
`source_scan_service` / `manifest_service`.

## Why this subsystem exists

Before Data Compass can normalize, reconcile, or reason about years of
fragmented marketing spreadsheets, it must be able to answer basic
custody questions without lying to itself: what files exist, where they
were found, what exact bytes they contain, whether those bytes have been
seen before (anywhere), and whether a path's content has changed since
the last time it was observed. Every later subsystem (workbook profiling,
raw ingestion, historical classification) depends on this evidence being
trustworthy and never silently rewritten.

## Source location and portability model

A user's source files may live on a local drive, an external drive, a
restored backup, or a copied folder tree on a different computer. Data
Compass must never treat an absolute filesystem path as canonical
identity, because absolute paths are the least portable thing about a
filesystem (drive letters change, usernames change, mount points change).

This is solved by splitting "portable identity" from "current access
location":

- **`SourceRoot`** (`source_roots` table) is the portable identity: a
  stable `source_root_id`, a human-assigned `label`, a creation
  timestamp, an `active` flag, and safe metadata. The label is what a
  human recognizes across machines ("Company Drive", "UAE Research
  Backup 2024").
- `SourceRoot.root_path` is the *current machine's* access path --
  explicitly documented as operational data, not identity. If the same
  logical source root is later restored to a different drive or
  computer, a human re-registers it (or a future prompt may add a
  "repoint" operation); the `source_root_id` and `label` are what stay
  stable, not the path.

Source roots are **explicitly registered only** -- there is no arbitrary
drive-crawling. `SourceRootService.register()` is the only way a source
root comes into existence, and it validates the path exists, is a
directory, does not collide with another active source root's path, and
does not dangerously overlap the Data Compass workspace (see below)
before any database write happens.

## Content identity vs. source occurrence vs. change history

The center of the identity model is refusing to collapse three genuinely
different concepts into one field:

1. **Content identity** (`ContentObject` / `content_objects`) -- *what
   bytes* were observed, identified by a cryptographic fingerprint
   (`algorithm`, `digest`, `size_bytes`), completely independent of any
   filename, path, or modified time. Two files anywhere, under any
   source root, with identical bytes resolve to the exact same
   `content_id` (see "Deterministic content identity" below).

2. **Source occurrence / location** (`SourceObservation` /
   `source_observations`) -- *where and when* those bytes (or an attempt
   to read them) were observed: a specific `relative_path` beneath a
   specific `source_root_id`, discovered by a specific processing run,
   at a specific time. This is where original filename, extension,
   discovery timestamp, and file classification live.

3. **Change history** -- a path is not a fact fixed for all time; its
   content can change between scans. Rather than overwriting a
   `SourceObservation` row in place when this happens, the old row is
   marked `is_current = 0` and a new row becomes the current one. The
   full history of what a path contained, and when, is retained.

4. **Archived bytes** (`ArchiveObject` / `archive_objects`) -- the
   immutable, content-addressed copy actually stored on disk. At most one
   archive object exists per content object (many observations, across
   many paths and source roots, may point at the same content object and
   therefore share one archive object).

This decomposition is what lets the five identity scenarios below all be
represented correctly without special-casing:

| Scenario | What happens |
|---|---|
| A. Exact duplicate copy (two paths, identical bytes) | One `content_object`; two `source_observation` rows, each `is_current=1`, sharing `content_id`. |
| B. Same filename, different bytes | Two different `content_object` rows (different digests); the shared filename is irrelevant to identity. |
| C. Same relative path changes later | The old `source_observation` row is superseded (`is_current -> 0`); a new row (new `content_id`, same path) becomes current. Nothing is rewritten in place. |
| D. Same content renamed/moved | A new `source_observation` row is created at the new path pointing at the *same* `content_id`; the old path's row (if the old file is gone) is left as history, or superseded on the same scan if the path still resolves to something else. |
| E. Idempotent re-scan, nothing changed | The existing current row's `last_confirmed_at` / `last_confirmed_run_id` are updated in place (`update_confirmation`); no new row, no new content object. |

## Deterministic content identity

`content_id` is **not** a random UUID. It is
`deterministic_id(algorithm, digest, namespace="data-compass-content-object")`
(see `data_compass.storage.content_repository.compute_content_id`) --
a stable, SHA-256-derived, UUID-shaped string. The same fingerprint
always produces the same `content_id`, on any machine, on any run. This
is what makes `ContentObjectRepository.get_or_create` safe to call
repeatedly without a race: `INSERT OR IGNORE` followed by a plain
`SELECT` is sufficient, because two calls with the same fingerprint can
never mint two different IDs.

`archive_id` is similarly deterministic:
`deterministic_id(content_id, namespace="data-compass-archive-object")`
(see `data_compass.storage.archive_repository.compute_archive_id`),
consistent with the "at most one archive object per content object"
invariant enforced by a unique index on `archive_objects.content_id`.

`source_root_id` and `observation_id`, by contrast, use random
(`new_id()`) identifiers: they are not derivable from content, since a
source root is a human registration decision and an observation is a
point-in-time event, not a content fact.

## Discovery

`data_compass.infra.discovery.discover()` performs a conservative,
read-only recursive walk beneath a source root's current path:

- Uses `os.walk(..., followlinks=False)` -- directory symlinks are never
  followed, which is what prevents traversal loops through symlinked
  directories.
- Prunes any directory matching an excluded absolute path (used to keep
  the walk from ever descending into the Data Compass workspace itself;
  see "Self-ingestion protection" below).
- Classifies every discovered file by extension only:
  `CANDIDATE_DATA` (`.xlsx`, `.xlsm`, `.xls`, `.csv`),
  `UNSUPPORTED` (any other regular file -- still registered and
  archived for custody/audit purposes; Phase 1 does not pretend to have
  parsed it), or `IGNORED` (a small fixed set of OS/editor junk
  filenames -- `.DS_Store`, `Thumbs.db`, `desktop.ini`, `.directory` --
  never fingerprinted, archived, or given a registry row at all).
- File symlinks are reported (with an error) rather than silently
  resolved or silently skipped; broken symlinks and permission errors
  become per-entry error markers, never an exception that aborts the
  whole scan.
- Relative paths are always POSIX-style (forward slashes), regardless of
  host OS, and Unicode filenames are preserved exactly as found -- no
  ASCII assumption anywhere in the walk.

**Extension is not proof of validity.** A `.xlsx` extension means
"candidate XLSX", not "verified valid workbook"; a `.csv` extension means
"candidate CSV", not "verified parseable CSV". Actual structural
validation is explicitly deferred to Prompts 4-5. No MIME sniffing is
performed in Phase 1.

## Fingerprinting and change-during-observation detection

`data_compass.infra.fingerprint.compute_fingerprint()` streams the file
in fixed-size chunks (default 1 MiB) through `hashlib.sha256`, never
loading a whole file into memory. Before and after hashing, it captures
`(st_size, st_mtime)`; if they differ, the file changed while being read
and `UnstableFileError` is raised rather than returning a fingerprint
that might not describe the bytes actually hashed. This is a best-effort
consistency check, not a hard guarantee -- POSIX filesystems do not offer
a portable "hash this file atomically" primitive, and Phase 1 makes no
stronger claim than "the size and mtime observed before and after
hashing matched." A file could theoretically be modified and restored to
an identical size/mtime within the hashing window; this is treated as an
acceptable, documented limitation, not a silent correctness gap.

Any `OSError` during stat/open/read (missing file, permission denied,
file vanished mid-scan) raises `FingerprintReadError`, distinct from
`UnstableFileError`, so the scan orchestration (see below) can record the
correct `ObservationOutcome` (`UNSTABLE` vs `FAILED`).

## Immutable archive

`data_compass.infra.archive_store` implements a content-addressed,
collision-safe archive under `<workspace>/source_archive/`:

```
source_archive/<algorithm>/<digest[0:2]>/<digest[2:4]>/<digest><safe-extension>
```

The path is *derived from* the verified fingerprint, never from the
original filename or path -- identical content always maps to the same
archive path regardless of source location or machine, and two different
pieces of content cannot collide on the same path (barring an actual hash
collision, which is treated as an integrity emergency, not a routine
case). `safe_extension()` guards the trailing extension: unsafe or
overly long characters fall back to a generic `.bin` suffix rather than
letting an unusual filename leak unsafe characters into the archive path.

**Safe copy and finalization (`store()`):**

1. If a valid, verified archive object already exists at the
   content-addressed destination, it is reused -- no redundant copy.
2. Otherwise, bytes are streamed (1 MiB chunks) into a temporary file
   (`.tmp-<random>`) in the *same* two-level shard directory as the
   final destination, so the finalizing `os.replace()` is an atomic
   rename on the same filesystem (both POSIX and Windows).
3. The temporary file is re-verified (recomputed fingerprint + size)
   before being finalized. If verification fails, the temp file is
   removed and `ArchiveIntegrityError` is raised -- a freshly-copied
   object that does not match its own expected fingerprint is never
   finalized into the archive.
4. If something already exists at the destination that does **not**
   match the expected digest, `store()` raises `ArchiveIntegrityError`
   rather than overwriting it. This is the "never silently overwrite
   archived content" rule from the Prompt 3 objective, implemented
   literally.
5. On any exception during the copy, the temporary file is cleaned up
   (best-effort) and the exception propagates -- no half-written file is
   ever left looking like a valid archive object at the final path.

**Verification (`verify_archive_object()`):** cheap checks (existence,
size) always run; a full digest recomputation only runs when explicitly
requested (`recompute=True`, the default for `archive verify`). Phase 1
deliberately does not recompute every archived object's hash on every
application startup -- that would not scale and is not needed for
Phase 1's actual usage pattern. The `archive verify` CLI command
re-verifies one object (by content ID) on demand and persists the
resulting `ArchiveStatus` (`VERIFIED` / `CORRUPT` / `MISSING`).

## Self-ingestion protection (mandatory)

Data Compass must never scan its own workspace as if it were user source
data -- that would archive the archive, fingerprint the database file,
and generally corrupt the custody chain. This is enforced in two
independent layers:

1. **At registration time** (`SourceRootService.register()`): the
   candidate path and the workspace root are compared via
   `Path.is_relative_to()` after both are resolved to absolute,
   canonical paths. Four relationships are distinguished and the first
   three are rejected with `WorkspaceError`:
   - the source root **equals** the workspace root -- rejected;
   - the source root is **an ancestor of** the workspace root (i.e. the
     workspace is nested inside the proposed source root, such as
     registering the user's whole home directory) -- rejected;
   - the workspace is **an ancestor of** the source root (i.e. the
     proposed source root is nested *inside* the workspace, such as
     `<workspace>/source_archive`) -- rejected. This is the
     engineering decision flagged as "if allowed" in the Prompt 3
     objective: Phase 1 disallows it unconditionally, since there is no
     legitimate reason to register any part of the Data Compass
     workspace itself as a place to scan for *external* source data.
   - the source root is **safely outside** the workspace, with no
     ancestor/descendant relationship in either direction -- allowed.
2. **At scan time** (`data_compass.infra.discovery.discover()`): even
   though registration already prevents the workspace from being a
   registered root, the discovery walker is *also* always called with
   the workspace root in `excluded_absolute_paths`, so if a workspace
   happens to be relocated underneath an already-registered, previously
   safe source root after registration, the walk still prunes it rather
   than silently descending into it. Defense in depth, not redundant
   paranoia.

All four scenarios above are exercised directly in
`tests/unit/test_source_root_service.py::TestWorkspaceOverlapProtection`.

## Orchestration: `SourceScanService`

`data_compass.services.source_scan_service.SourceScanService.scan()` is
the single place that sequences discovery, fingerprinting, content
identity resolution, archiving, and registry writes for one source root,
using the Prompt 2 processing-run and audit-event foundations:

1. Validates the source root is registered and active (fails fast,
   before creating a run, if not).
2. Creates a `source_scan` processing run and transitions it to
   `RUNNING`.
3. If the source root's current path is missing or not a directory, the
   run is failed immediately (`FailureCategory.OPERATIONAL`) -- nothing
   can be scanned, so this is a run-level failure, not a per-file one.
4. Runs `discover()` (excluding the workspace root).
5. For each discovered, non-ignored entry: fingerprints it; resolves or
   creates its `ContentObject`; compares against any existing *current*
   observation for that path to decide whether this is a brand-new
   registration, an idempotent re-confirmation, or a content change that
   supersedes the previous observation; optionally archives the content
   (skipped entirely if it is already archived, by content ID).
6. Isolated per-file problems (unreadable file, file changed during
   hashing) never abort the scan -- they are recorded as `FAILED` /
   `UNSTABLE` observations and counted; the run still completes, marked
   `COMPLETED_WITH_WARNINGS` if any such file existed.
7. An `ArchiveIntegrityError` (the archive store detected a mismatched
   existing destination) is **not** an isolated failure -- it is treated
   as integrity-threatening, fails the run immediately
   (`FailureCategory.INTERNAL`), and re-raises so the caller cannot
   mistake the scan for a success.
8. On completion, the run's `summary` carries the full aggregate counters
   (`candidate_data`, `unsupported`, `registered`, `reconfirmed`,
   `superseded`, `unstable`, `failed`, `archived_new`, `archived_reused`,
   `directories_visited`, `directories_skipped_excluded`, `ignored`).

## Audit event granularity policy

A scan emits **exactly two** audit events regardless of how many files it
processes: the standard `run_created` / `run_started` /
`run_completed`-or-`run_failed` events (via `RunService`, already
established in Prompt 2), plus exactly one `source_scan_summary` event
carrying the full aggregate counters as its payload. It never emits one
audit event per file -- with potentially thousands of files per scan,
per-file events would flood the audit log without adding information
beyond what the aggregate counters and the (indexed, queryable)
`source_observations` table already provide. If a future prompt needs to
answer "what happened to file X specifically," the answer is the
`source_observations` table (which is retained, bounded-query-able
history), not the audit log.

## Portable source manifest

`data_compass.services.manifest_service.ManifestService` exports a JSON
snapshot of the registry (source roots, content objects, source
observations, archive objects) for inspection, diffing, or handoff. By
default (`include_machine_paths=False`), it **excludes** each source
root's current `root_path` -- the only field in the entire registry that
is machine-specific/operational rather than portable identity. Every
other field (IDs, labels, relative paths, content digests,
archive-relative paths, timestamps) is already portable. Two independent
"machines" scanning the same underlying bytes at completely different
absolute paths produce byte-identical `content_id`/digest values in their
respective manifests (see
`tests/integration/test_portability.py::TestSourceCustodyPortability`).

The manifest is explicitly **not** the final backup/restore engine
(reserved for Prompt 21) -- it is a read-only, non-secret inventory
export, useful for inspection and future cross-machine reconciliation,
not a mechanism for restoring archived bytes.

## What this subsystem deliberately does not do

Per the Prompt 3 objective, none of the following exist yet, and none of
the code in this subsystem assumes they do: opening workbooks, sheet
enumeration, header detection, formula/merged-cell/comment inspection,
raw row ingestion, schema mapping, semantic column interpretation,
historical classification extraction, normalization, entity resolution,
taxonomy, provenance/evidence graphs, intelligence scoring, human review,
or backup/restore. Source custody establishes *that* a file exists, what
its bytes are, and where it was found -- nothing about what is inside it.
