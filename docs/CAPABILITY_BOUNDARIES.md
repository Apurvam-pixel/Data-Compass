# Subsystem Capability Boundaries

Each future Phase 1 subsystem owns a specific, bounded responsibility.
This document exists so that as each subsystem is implemented (one or two
roadmap prompts at a time, in separate sessions), it stays inside its own
lane rather than absorbing responsibilities that belong to a neighboring
subsystem. See `docs/DOMAIN_VOCABULARY.md` for the terms used below and
`docs/PHASE_1_ROADMAP.md` for when each subsystem arrives.

## Source archive and registry (Prompt 3)

**Owns:** source-file identity, immutable archival preservation,
fingerprinting, discovery registration, duplicate-file detection,
source-file lifecycle (discovered / archived / quarantined / etc.).

**Does not own:** understanding what is *inside* a file (that's workbook
profiling), interpreting business meaning (that's schema mapping).

## Workbook profiling (Prompts 4-5)

**Owns:** structural inspection of a registered source file -- sheet
names, column headers, row counts, data-type hints -- without claiming to
understand business semantics.

**Does not own:** deciding what a column *means* (schema mapping), reading
every row's full content into canonical structures (raw ingestion).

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
