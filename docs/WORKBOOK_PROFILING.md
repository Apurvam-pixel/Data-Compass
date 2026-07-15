
# Workbook Structural Profiling (Prompt 4)

This document is the design reference for the workbook/worksheet
structural-profiling subsystem introduced in Phase 1 Prompt 4. It
complements `docs/SOURCE_CUSTODY.md` (Prompt 3): source custody answers
"what files exist and are they safely preserved?"; structural profiling
answers "what is the shape of an already-archived file?" -- sheet names,
visibility, dimensions, cell/formula/merge/hyperlink counts, hidden
rows/columns. It never interprets business meaning (that is schema
mapping, Prompts 8-9) and never captures full cell contents (that is raw
ingestion, Prompts 6-7). See `docs/CAPABILITY_BOUNDARIES.md` "Workbook
profiling".

## Core principle: shape, not content, never executed

A structural profile records facts about a workbook's *structure* --
never its business data, and never anything that would require
executing code embedded in the file. Concretely, Data Compass:

- **Never executes macros.** VBA project bytes (`xl/vbaProject.bin`) are
  only checked for *presence*; they are never extracted, disassembled, or
  run.
- **Never evaluates formulas.** A formula's presence and cell location
  are counted; its text (`<f>...</f>`) and cached result (`<v>...</v>`)
  are never re-computed, and the formula's textual content itself is not
  persisted as a queryable structural fact (only a boolean-derived count
  exists: `formula_cell_count`).
- **Never follows hyperlinks or external references.** Their *presence*
  and count are recorded; the URL/target is never fetched or resolved.
- **Never stores full cell values.** No table in migration `0004` has a
  column capable of holding arbitrary cell content. `non_empty_cell_count`
  is a count, not a value dump.

This is a security/threat-model requirement, not merely a convenience:
a workbook is untrusted input by construction (it originated outside
Data Compass, in someone else's spreadsheet tooling), and the profiler
must remain safe to run against a hostile or corrupted file.

## Format support matrix

| Extension | Physical signature | `DetectedFormat` | Supported for structural profiling? |
|---|---|---|---|
| `.xlsx` | ZIP + required OOXML parts, non-macro content type | `OOXML_XLSX` | **Yes** -- `stdlib_ooxml_v1` reader |
| `.xlsm` | ZIP + required OOXML parts, macro-enabled content type and/or `vbaProject.bin` | `OOXML_XLSM` | **Yes** -- `stdlib_ooxml_v1` reader (macros never executed) |
| `.xls` | OLE/CFB signature + `.xls` extension | `LEGACY_XLS` | **No** -- no safe stdlib-only reader in Phase 1; detected and preserved (already archived, Prompt 3), never parsed. `ProfileStatus.UNSUPPORTED`. |
| `.xlsx`/`.xlsm` with OLE/CFB signature | OLE/CFB signature + `.xlsx`/`.xlsm` extension | `POSSIBLY_ENCRYPTED` | **No** -- this is the standard container shape for a password-protected/encrypted OOXML package (MS-OFFCRYPTO). Data Compass never attempts to bypass encryption. `ProfileStatus.BLOCKED_ENCRYPTED`, reserved for future human review. |
| `.csv` (or similar) | Plausible delimited text | `DELIMITED_TEXT` | **Deliberately deferred** -- see "CSV policy" below. `ProfileStatus.DEFERRED`. |
| any | Valid ZIP, missing required OOXML parts | `ZIP_NOT_OOXML` | No -- e.g. an arbitrary ZIP or a different OOXML document type renamed to look like a workbook. `ProfileStatus.FAILED`. |
| any | ZIP-signed but corrupt/truncated, or safety-limit violation | `INVALID_ZIP` | No. `ProfileStatus.FAILED`. |
| any | Neither ZIP nor OLE/CFB signature, not plausible text | `UNKNOWN` | No. `ProfileStatus.FAILED`. |

Extension is always a **hint**, never proof: `identify_format()`
determines the physical format from magic-byte signatures and, for
ZIP-shaped files, actual container inspection -- never by trusting the
declared extension. `extension_format_agree` is reported so a truthful
mismatch (e.g. a `.xlsm` file renamed `.xlsx`) is visible rather than
silently accepted or silently misclassified.

### CSV policy (deferred)

CSV is recognized (`DELIMITED_TEXT`) but full structural profiling
(column count/header detection/row count) is deliberately **not**
implemented in Prompt 4. A CSV has no native "worksheet" or "workbook"
concept to inventory the way OOXML does (no sheet names, no merges, no
formulas, no visibility) -- building a bespoke CSV structural model here
would be premature relative to Prompts 6-9 (raw ingestion, schema
mapping), which are the natural place delimited-text structure belongs.
Every CSV content object is truthfully recorded with
`ProfileStatus.DEFERRED` rather than silently skipped or misreported as
profiled.

## Profiler identity and idempotency

A workbook profile's identity is the triple
`(content_id, profiler_name, profiler_version)`, exactly mirroring the
deterministic-ID pattern Prompt 3 established for `content_id`/
`archive_id` (`docs/DECISIONS.md` D12):

```
workbook_profile_id = deterministic_id(content_id, profiler_name, profiler_version,
                                        namespace="data-compass-workbook-profile")
worksheet_profile_id = deterministic_id(workbook_profile_id, sheet_index,
                                         namespace="data-compass-worksheet-profile")
```

`profiler_name`/`profiler_version` (currently
`"data_compass_structural_profiler"` / `"1.0.0"`,
`data_compass.services.workbook_profiling_service.PROFILER_NAME`/
`PROFILER_VERSION`) identify the *profiling logic itself* -- which
structural facts it computes and which warning codes it can emit. This
is a broader concept than `reader_backend` (e.g. `"stdlib_ooxml_v1"`),
which identifies the specific parsing engine used for one format and can
evolve independently.

Because profiling immutable, content-addressed bytes with a fixed
profiler version is a pure function, re-profiling the same content under
the same profiler identity always resolves to the **same row** and
**replaces** its fields (`WorkbookProfileRepository.upsert`) rather than
refusing a second write or creating a duplicate. This is not a violation
of `docs/DATA_INVARIANTS.md` #1 ("never overwrite the historical
truth") -- that invariant is about *source* data; a structural profile is
a derived, re-derivable fact about immutable bytes, and safely replacing
it lets a previously `FAILED`/incomplete attempt be corrected in place.
Anyone needing before/after history of profiling *attempts* (as opposed
to the current best-known structural facts) relies on the
processing-run/audit-event trail (Prompt 2), not row history here.
Worksheet profiles and warnings use a "replace all children for this
workbook profile" strategy on re-profile
(`WorksheetProfileRepository.replace_all_for_workbook`,
`ProfileWarningRepository.replace_all_for_workbook`) so a workbook whose
sheet count or warning set differs between two profiling attempts (e.g.
the first attempt failed partway through) never accumulates stale rows.

Bumping `PROFILER_VERSION` (never `PROFILER_NAME` for an ordinary
version bump) is the intended way a future change to the profiling
logic itself (new structural fields, a fixed counting bug) would
deterministically mint new profile IDs and cause re-profiling, without
disturbing old profiles computed under the prior version.

## Format identification (`data_compass.infra.format_detection`)

`identify_format(path, *, declared_extension, limits)` determines the
physical format independent of the declared extension:

1. Read an 8-byte header. `PK\x03\x04` (non-empty ZIP) or `PK\x05\x06`
   (empty ZIP) -> ZIP-shaped; dispatch to container inspection.
   `\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1` -> OLE/CFB-shaped (legacy `.xls`
   or an encrypted OOXML wrapper, disambiguated only by the *declared*
   extension -- a documented heuristic, not forensic proof of either
   format).
2. For ZIP-shaped files: open with `zipfile.ZipFile`, run
   `check_archive_safety()` (declared-size pre-check, see "Security
   requirements" below) before touching any member, confirm the required
   OOXML parts (`[Content_Types].xml`, `xl/workbook.xml`) are present,
   check for `xl/vbaProject.bin` and a macro-enabled content type to
   distinguish `.xlsx` from `.xlsm`.
3. For a `.csv`-declared file that is neither ZIP- nor OLE-shaped: a
   conservative "looks like text" heuristic (no NUL bytes, decodes as
   UTF-8 or control-character-free Latin-1) -- never a full CSV
   dialect/structure parser.
4. Anything else -> `UNKNOWN`, truthfully, rather than guessed.

`extension_format_agree` and a `warnings` tuple (e.g.
`"extension_format_mismatch: ..."`) are always computed relative to the
*detected* format, never used to override it.

## OOXML structural reader (`data_compass.infra.ooxml_reader`)

`read_ooxml_structure(path, *, limits)` performs the actual structural
scan of a file already confirmed `OOXML_XLSX`/`OOXML_XLSM`. Deliberately
**stdlib-only** (`zipfile` + `xml.etree.ElementTree`), never `openpyxl`
-- see `docs/DECISIONS.md` D16 for the full rationale.

Workbook-level facts (from `xl/workbook.xml` and
`xl/_rels/workbook.xml.rels`): sheet name/order/visibility
(`state="hidden"`/`"veryHidden"` attribute, absent means visible),
defined-name count, external-reference count, `<workbookProtection>`
presence, `<calcPr calcMode="...">`, and `<workbookPr date1904="...">`
(the 1900 vs. 1904 date-epoch system).

Worksheet-level facts (from each `xl/worksheets/sheetN.xml`, streamed via
`ET.iterparse`):

- **Reported dimension** (`<dimension ref="A1:C10"/>`) -- the
  producer-declared bounds, which real-world spreadsheets sometimes
  overstate (e.g. after deleting rows without recalculating the
  dimension).
- **Observed bounds** -- computed *only* from cells that actually contain
  a value/inline-string/formula (`<v>`/`<is>`/`<f>`), never from a bare
  `<row r="N"/>` shell with no populated cells and never from the
  reported dimension. This is a deliberate, tested distinction (see
  `tests/unit/test_ooxml_reader.py::test_observed_bounds_come_only_from_actual_populated_cells`)
  so "reported" and "observed" never silently collapse into each other.
- Non-empty cell count, populated row count, merged-range count
  (`<mergeCells>`/`<mergeCell>`), formula-cell count (`<f>` presence
  only, never evaluated), hyperlink count (`<hyperlinks>`/`<hyperlink>`),
  hidden-row count (row `hidden` attribute), hidden-column count
  (`<cols><col hidden="1">`, counted as a column-number range), and
  comment presence (detected via the worksheet's own `_rels` file
  referencing a `.../comments` relationship type -- presence only, never
  comment text).

### Bounded memory

Worksheet XML is parsed with `ET.iterparse(events=("start", "end"))`,
clearing each `<row>` (and its already-processed `<c>` children) as soon
as it has been scanned, so memory use does not grow with worksheet size
-- verified directly against a 499-row synthetic sheet in
`tests/unit/test_ooxml_reader.py::TestZipSafetyEnforcedDuringRead`.

### Safe partial failure

Every level of this reader is designed so **one bad part never aborts
the rest of the workbook** (`docs/DATA_INVARIANTS.md` #2 -- no candidate
may simply vanish without a trace):

- A sheet whose relationship target cannot be resolved, or whose XML is
  malformed/truncated, is recorded as an incomplete `WorksheetStructure`
  with a warning (`sheet_target_unresolved` / `worksheet_xml_malformed`)
  -- the remaining sheets are still scanned normally.
- Only a genuinely fatal condition (missing `xl/workbook.xml` entirely,
  or an archive-level safety-limit violation) raises
  `OoxmlStructuralReadError`, which the service layer turns into a
  `ProfileStatus.FAILED` profile with a recorded warning -- never an
  uncaught crash of the calling processing run.

## Security requirements: ZIP-bomb and resource-exhaustion discipline

OOXML files are ZIP containers; a hostile or corrupted package could
declare misleadingly small sizes while decompressing to something huge,
or contain an excessive number of members, purely to exhaust memory/CPU
during profiling. `data_compass.infra.zip_safety` implements two
independent, complementary layers of defense (`ZipSafetyLimits`,
configurable, generous defaults -- not tiny values that would reject
legitimate large workbooks):

1. **Declared-size pre-check** (`check_archive_safety`): reads only the
   ZIP central directory (`ZipFile.infolist()`, never decompresses) to
   check member count, per-member declared uncompressed size, total
   declared uncompressed size, and declared compression ratio, *before*
   any member is opened. Rejects the overwhelming majority of
   pathological packages for free.
2. **Bounded-read wrapper** (`BoundedReader`): because a sufficiently
   adversarial DEFLATE stream can decompress to more bytes than its own
   central-directory header declares, streaming reads of worksheet XML
   are wrapped so that exceeding the per-member byte cap *while actually
   reading* raises immediately, regardless of what the archive claimed.

This is a practical, tested mitigation (`tests/unit/test_zip_safety.py`,
`tests/unit/test_ooxml_reader.py::TestZipSafetyEnforcedDuringRead`), not
a claim of perfect zip-bomb immunity against every conceivable
compression algorithm edge case.

## Profile status model

Every profiling attempt ends in exactly one `ProfileStatus`
(`data_compass.domain.profile.ProfileStatus`):

- `COMPLETED` -- structural profiling completed with no warnings.
- `COMPLETED_WITH_WARNINGS` -- completed, but one or more non-fatal
  structural anomalies were recorded (e.g. an unresolved sheet, a
  malformed worksheet part isolated to that sheet).
- `UNSUPPORTED` -- the detected format has no safe reader (legacy `.xls`).
- `BLOCKED_ENCRYPTED` -- appears password-protected/encrypted; never
  bypassed, reserved for future human review.
- `DEFERRED` -- not a workbook container at all (CSV); full structural
  profiling deliberately deferred (see "CSV policy").
- `FAILED` -- invalid/malformed/unrecognized container, or an unexpected
  read error. Always carries at least one `ProfileWarning` explaining
  why (see `docs/DECISIONS.md` D17) -- a `FAILED` profile is never left
  with zero diagnostic explanation.
- `PENDING` -- reserved for a future asynchronous/queued profiling path;
  not produced by the synchronous Prompt 4 service.

## Bounded batch profiling

`WorkbookProfilingService.profile_pending(limit=...)` profiles up to
`limit` archived content objects that have no profile yet under the
current profiler identity
(`WorkbookProfileRepository.list_unprofiled_content_ids` -- a bounded,
indexed join against `archive_objects`, never an unbounded scan pulled
into Python). One processing run wraps the whole batch; each content
object's own outcome is counted independently, and one bad/unsupported
workbook never aborts the rest of the batch -- exactly mirroring Prompt
3's `SourceScanService` isolated-failure policy
(`docs/DECISIONS.md` D14).

## Portable structural-profile export

`data_compass.services.profile_export_service.ProfileExportService`
mirrors Prompt 3's `ManifestService` export shape/pagination discipline.
Nothing in the export is ever machine-specific: every field (IDs,
`content_id`, detected format, counts/bounds, `internal_sheet_ref`) is
already portable by construction. `internal_sheet_ref` (e.g.
`"xl/worksheets/sheet1.xml"`) is a path *inside* the archived ZIP
container -- portable identity of a part within immutable bytes, never a
filesystem path on the current machine. There is no redaction step
(unlike `ManifestService`'s `include_machine_paths` flag) because a
structural profile never captures a machine-specific path in the first
place, and never captures full cell business content to begin with (see
"Core principle" above) -- there is nothing to redact.

## Known limitations

- No safe reader exists for legacy `.xls` (OLE/CFB binary format) in
  Phase 1; it is detected and preserved (Prompt 3 archival already
  applies) but never structurally parsed.
- Encrypted/password-protected OOXML packages are detected via a
  documented heuristic (OLE/CFB signature + `.xlsx`/`.xlsm` extension),
  not forensic certainty, and are never decrypted or bypassed.
- CSV structural profiling is deliberately deferred (see "CSV policy").
- Comment *presence* is detected via the worksheet's relationships file;
  comment *text* is never captured (out of scope -- would be cell
  business content).
- Hidden-column counting treats each `<col min max hidden="1">` range as
  contributing `(max - min + 1)` columns; overlapping ranges from a
  hand-edited or unusual producer could double-count in a pathological
  case -- not observed in practice and not guarded against with an extra
  deduplication pass, since the count is a diagnostic signal, not a
  billing-grade number.
- The ZIP-bomb defenses are a practical mitigation, not a proof of
  immunity against every conceivable adversarial compression technique.
