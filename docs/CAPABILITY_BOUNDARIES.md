# Subsystem Capability Boundaries

Each future Phase 1 subsystem owns a specific, bounded responsibility.
This document exists so that as each subsystem is implemented (one or two
roadmap prompts at a time, in separate sessions), it stays inside its own
lane rather than absorbing responsibilities that belong to a neighboring
subsystem. See `docs/DOMAIN_VOCABULARY.md` for the terms used below and
`docs/PHASE_1_ROADMAP.md` for when each subsystem arrives.

## Source archive and registry (Prompt 3) **[implemented]**

**Owns:** source-root registration and overlap protection, recursive
discovery, streaming content fingerprinting, immutable content-addressed
archival, source-observation registry (content identity vs. occurrence
vs. change history, kept as three distinct concepts), exact-duplicate
detection, and the portable source manifest export. See
`docs/SOURCE_CUSTODY.md` for the full design.

**Does not own, and does not do:** understanding what is *inside* a file
(sheet structure, headers, rows -- that's workbook profiling, Prompts
4-5), interpreting business meaning (schema mapping, Prompts 8-9),
deciding whether a `.xlsx`/`.csv` extension actually corresponds to a
well-formed workbook (extension is a discovery-time classification hint
only, never validated structurally in this subsystem).

## Workbook profiling (Prompts 4-5) **[Prompt 4 implemented]**

**Owns:** structural inspection of an already-archived content object --
physical format identification (independent of declared extension),
workbook inventory (sheet names/order/visibility, defined names, macro/
protection indicators), worksheet structural inventory (reported vs.
observed dimensions, non-empty cell/populated-row counts, merge/formula/
hyperlink/comment counts, hidden rows/columns) -- without claiming to
understand business semantics, and without ever executing macros,
evaluating formulas, or following hyperlinks/external references. See
`docs/WORKBOOK_PROFILING.md` for the full design.

**Does not own, and does not do:** deciding what a column *means* (schema
mapping, Prompt 8-9), reading every row's full cell content into
canonical structures (raw ingestion, Prompt 6-7 -- a structural profile
never stores cell business content, only counts/bounds/flags), header
detection or data-type inference (reserved for Prompt 5 / schema
mapping), full CSV structural profiling (deliberately deferred -- see
`docs/WORKBOOK_PROFILING.md` "CSV policy"), or parsing legacy `.xls`/
encrypted OOXML content (no safe reader exists for these in Phase 1;
truthfully recorded as `UNSUPPORTED`/`BLOCKED_ENCRYPTED`, never silently
skipped).

## Raw ingestion (Prompts 6-7)

**Owns:** lossless capture of source records and values into raw records/
raw values, preserving originals verbatim.

**Does not own:** normalization, semantic mapping, or any interpretation
of values.

## Schema mapping (Prompts 8-9)

**Owns:** translation between source-specific structures (columns,
sheet layout) and Data Compass's own canonical fields.

**Does not own:** cleaning/standardizing the values themselves
(normalization), deciding entity identity (entity resolution).

## Historical segregation (Prompt 10)

**Owns:** preservation of the user's pre-existing research organization
(folders, filenames, worksheet names, hand-built lists) as historical
classifications, linked to the source occurrences they came from.

**Does not own:** producing new, system-generated classifications (that's
taxonomy/classification) -- it only preserves what the user already
built.

## Normalization (Prompts 11-12)

**Owns:** producing standardized/cleaned representations of raw values.

**Does not own, and must never do:** overwrite or delete the raw value it
was derived from. A normalized value always exists *alongside* its raw
source, never in place of it.

## Entity resolution (Prompts 13-15)

**Owns:** candidate generation, matching evidence, master-entity linking,
and reversible identity decisions (merge/split).

**Does not own, and must never do:** delete source occurrences that were
part of a resolved or rejected match. A merge/split is a linking decision
with history, not data deletion.

## Taxonomy / classification (Prompt 16)

**Owns:** multi-dimensional categorization (industry, company type, HSN
code, etc.), each classification tagged with its origin (historical /
evidence-based / system inference).

**Does not own, and must never do:** collapse historical classifications
and system inferences into a single undifferentiated category field (see
`docs/DATA_INVARIANTS.md` #4). Intelligence-derived classifications must
never be presented as though they were the user's own historical
organization.

## Evidence / provenance (Prompt 17)

**Owns:** traceability of every data fact and transformation back to its
source occurrence(s).

**Does not own, and must never be treated as a substitute for:** the
audit-event log. Audit events describe system/user *actions*; provenance
describes *why a data fact exists*. See `data_compass.domain.audit` for
the explicit distinction already implemented in Prompt 2.

## Intelligence / confidence (Prompts 18-19)

**Owns:** explainable, system-derived conclusions with recorded
confidence.

**Does not own, and must never do:** masquerade as historical human
classification, or silently override a lower-confidence-but-human-
verified fact without going through human review.

## Human review (Prompt 20)

**Owns:** unresolved or consequential decisions requiring review, as
review cases with their own lifecycle.

**Does not own:** direct database mutation outside the reviewed decision's
recorded scope; a review decision must itself be auditable and traceable,
not a silent edit.

## Validation / recovery (Prompt 21)

**Owns:** reconciliation, integrity checks, recovery, backup/restore
hardening, and system-wide verification.

**Does not own:** any single subsystem's business rules -- it verifies
that other subsystems are honoring their own invariants, it does not
redefine them.

## Cross-cutting forbidden shortcuts

These apply across every subsystem above, not just one:

- Normalization must not overwrite raw values.
- Entity resolution must not delete source occurrences.
- Intelligence must not masquerade as historical human classification.
- UI/CLI code must not directly rewrite provenance history.
- Source discovery must not become semantic schema mapping.
- Audit events must not be treated as a substitute for data provenance.
- No subsystem may bypass the service/use-case boundary (Prompt 2) to
  manipulate storage tables directly from the CLI or a future UI.
- No subsystem may introduce a new persisted concept without an additive
  migration and an entry in `docs/DOMAIN_VOCABULARY.md`.
