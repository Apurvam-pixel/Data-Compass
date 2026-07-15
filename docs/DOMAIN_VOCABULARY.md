# Domain Vocabulary

Canonical meaning for every major Data Compass concept. The goal of this
document is not to describe what is implemented (see
`docs/IMPLEMENTATION_LEDGER.md` for that) -- it is to fix what each word
*means*, so that later prompts (implemented across many separate sessions)
never redefine a term or use two different words for the same thing.

If a future prompt needs a concept not listed here, add it to this
document as part of that prompt's work, in the same section style, rather
than inventing ad hoc terminology inline in code comments.

Status markers: **[implemented]** the concept has real code behind it
today; **[modeled]** the concept exists as a domain placeholder or is
referenced by an implemented concept but has no dedicated model yet;
**[future]** purely a definition for later prompts, nothing exists yet.

## Foundational concepts

**Workspace** **[implemented]** -- The user-configured directory tree
holding all actual Data Compass data: source archive, database, logs,
exports, backups, quarantine, processing state, manifests. Lives outside
the application repository. See `docs/PORTABILITY_AND_RECOVERY.md` and
`data_compass.config.paths.WorkspaceLayout`.

**Application repository** **[implemented]** -- This Git repository:
source code, tests, docs, migrations, configuration templates. Contains
no real marketing data, no secrets, no workspace contents.

**Processing run** **[implemented]** -- A durable record of one
execution of a Data Compass operation (e.g. future source discovery,
ingestion, normalization, entity resolution). Identified by a stable
`run_id`, carries a `run_type`, a lifecycle `status`, timestamps, an
optional parent run, and extensible context/summary/metrics. See
`data_compass.domain.runs.ProcessingRun` and the "Processing Run Model"
section of `docs/ARCHITECTURE.md`.

**Audit event** **[implemented]** -- An append-only record that the
system or a user *did something* at a point in time (e.g. "run X was
created", "run X failed"). Distinct from provenance/evidence (below).
See `data_compass.domain.audit.AuditEvent`.

## Concepts for future source-handling prompts (not yet implemented)

**Source file** **[future, Prompt 3]** -- A single physical file
discovered in the user's existing research (a workbook, CSV, etc.),
identified by a stable identity independent of where it currently sits on
disk. Original bytes are never modified once registered (see
`docs/DATA_INVARIANTS.md` #1).

**Source file version / observed file instance** **[future, Prompt 3]**
-- Because the same logical source file may be re-encountered (moved,
copied, re-exported) across multiple discovery passes, the architecture
distinguishes the *logical source file identity* from each *observed
instance* of encountering it (a specific path, size, and modified time at
a specific discovery time). A source file has one identity and
potentially many observed instances.

**Source occurrence** **[future, Prompts 6-10]** -- A single raw
record's appearance within a specific source file (e.g. "row 42 of sheet
'Customers' in file X"). One real-world fact may have many source
occurrences across many files; one source file has many source
occurrences within it.

**Raw record** **[future, Prompt 6-7]** -- A losslessly captured row/unit
of data from a source occurrence, before any interpretation. Preserves
original values verbatim, including data that looks malformed or
inconsistent.

**Raw value** **[future, Prompt 6-7]** -- A single cell/field value
within a raw record, in its original, uninterpreted form.

**Canonical field** **[future, Prompt 8-9]** -- A normalized, named
concept in Data Compass's own schema (e.g. "company_name",
"registered_country") that many different source-specific column names
may map onto.

**Normalized value** **[future, Prompt 11-12]** -- A cleaned/standardized
representation of a raw value, stored *alongside* (never replacing) the
raw value it was derived from (see `docs/DATA_INVARIANTS.md` #1).

**Master entity / master company** **[future, Prompt 13-15]** -- A single
resolved real-world entity (typically a company) that one or more source
occurrences have been linked to, with a documented confidence and
reversible decision history. A master entity is a *conclusion*, not a
row; many source occurrences may point at zero, one, or (temporarily,
pending review) multiple candidate master entities.

**Classification** **[future, Prompt 16]** -- A categorization of a
master entity or source occurrence along some dimension (industry,
company type, HSN code, etc.). Classifications are always tagged with
their origin (see next two terms) and multiple classifications along the
same dimension may coexist with different origins and confidences.

**Historical classification** **[future, Prompt 10, 16]** -- A
classification whose origin is the user's own pre-existing manual
research organization (folder structure, filenames, worksheet names,
hand-built lists). Preserved as-is; never silently overwritten or
"corrected" by system inference (see `docs/DATA_INVARIANTS.md` #4).

**System inference** **[future, Prompt 18-19]** -- A classification or
conclusion the system derived itself (e.g. via pattern matching or future
AI-assisted classification), always carrying a confidence and an
explanation. Must never be presented as though it were a historical
classification or a verified evidence-based assertion (see "Capability
Boundaries" in `docs/ARCHITECTURE.md`).

**Evidence-based assertion** **[future, Prompt 17]** -- A data fact
directly traceable to one or more specific source occurrences, as opposed
to a system inference derived through pattern-matching/heuristics/future
AI assistance. The distinction is about *how confidently and directly*
the fact is grounded in source data, which is itself recorded via...

**Evidence** **[future, Prompt 17]** -- The recorded linkage between a
data fact and the specific source occurrence(s), transformation(s), and
rule(s) that produced it. Answers "why does this fact exist and where
did it come from" -- see the audit-event-vs-provenance distinction in
`data_compass.domain.audit`.

**Provenance / lineage** **[future, Prompt 17]** -- The full traceable
path of a data fact from original source occurrence(s) through every
transformation (raw -> normalized -> classified -> resolved) to its
current form. Built from evidence records; not the same thing as the
audit-event log of system actions.

**Review case** **[future, Prompt 20]** -- A durable record of an
unresolved or consequential decision requiring human judgment (e.g.
ambiguous entity match, conflicting classification), with its own
lifecycle distinct from (but potentially referencing) a processing run.

**Quarantine item** **[future, Prompt 6-7 onward]** -- A source
occurrence or raw record that could not be safely processed and is set
aside with a recorded reason, satisfying the "every record has an
explainable state" invariant (`docs/DATA_INVARIANTS.md` #2) without being
silently dropped.

**Export / compiled output** **[future, Prompt 22]** -- A generated,
point-in-time output derived from the Marketing Intelligence Foundation
for consumption outside Data Compass (e.g. handoff to Phase 2). Always
derived, never a second source of truth.

## Relationship diagram (conceptual, not all entities implemented yet)

```
source file --(observed as)--> source occurrence --(captured as)--> raw record --(has)--> raw value
                                                                          |
                                                                          v
                                                     canonical field <--(mapped via schema mapping)
                                                          |
                                                          v
                                                normalized value  (raw value preserved alongside)
                                                          |
                                                          v
                                    master entity <--(entity resolution, evidence-backed)--> classification
                                          |                                                        |
                                          v                                                        v
                                   review case (if ambiguous)                    historical classification
                                                                                  or system inference (tagged)
```

Every arrow above that does not yet have implemented code is documented
here so the *shape* of the system is fixed before any of it is built.
