# Data Invariants

These rules are non-negotiable. Any future prompt or change that would
violate one of these must stop and raise the conflict rather than
proceeding silently.

## 1. Never overwrite the historical truth

Original source files and their original values must remain preserved,
unmodified, once they enter the system. Normalization, cleaning,
deduplication, classification, and inference must create **new**
representations or layers (additional tables, additional columns,
additional linked records) — never overwrite or delete the original
representation.

## 2. Never silently discard data

Every discovered source record must eventually reach one, and only one,
of these explainable states:

- successfully processed;
- intentionally excluded, with a recorded reason;
- quarantined, with a recorded reason;
- awaiting human review;
- failed, with a recorded error.

There must be no code path where a source record is read and then simply
vanishes without a trace. When later prompts implement ingestion, every
batch operation must be able to reconcile "records in" against "records
accounted for" and prove the counts match.

## 3. Always preserve provenance

The system must always be able to answer: *where did this information
come from?* As later prompts introduce ingestion and entity resolution,
every derived fact must be traceable back through: source file → source
file identity → original folder/context → workbook → worksheet → row →
(eventually) cell-level evidence.

## 4. Preserve historical segregation

Years of manual human classification (by country, company type, HSN
code, importer type, curated customer/competitor lists, industry,
folder structure, filename conventions, worksheet names, ad-hoc
categories) are valuable intelligence in their own right. Building a
smarter, normalized classification system later must not discard or
silently supersede this history. The architecture must support the
coexistence of:

1. original/historical human classification;
2. evidence-based normalized facts;
3. system-generated or inferred classifications;

as distinguishable, simultaneously-queryable layers.

## 5. One real-world company may have many source occurrences

Never assume one spreadsheet row equals one unique company. The
architecture must support many raw source records and many historical
classifications resolving (with appropriate confidence) to one master
company entity — or remaining unresolved pending human review.

## 6. Uncertainty must be represented, not forced away

The system must be able to represent confidence levels, conflicting
evidence, unresolved duplicate candidates, ambiguous schema mappings,
human-review requirements, and reversible decisions. No subsystem may
force a low-confidence guess to look identical to a verified fact.

## 7. Identity rules

- Row position (spreadsheet row number, list index, insertion order) is
  never a permanent identity once data is ingested.
- Every persisted record gets a stable identifier at creation
  (`data_compass.identifiers.new_id`) that never changes even if content
  is later corrected.
- Where identity should be derivable from content (e.g. "the same source
  file appearing twice should register as the same source file"), a
  deterministic identifier (`data_compass.identifiers.deterministic_id`)
  is used so re-processing the same input is idempotent, not
  duplicate-generating.
- All persisted records carry `created_at` (set once) and `updated_at`
  (set on mutation) as timezone-aware UTC timestamps.

## 8. Confidentiality

Real marketing datasets and any operational data must never be committed
to the Git repository. They live only in the user-configured workspace
(see `docs/PORTABILITY_AND_RECOVERY.md`), which is excluded from version
control by `.gitignore`.

## 9. Audit events are not provenance

A durable, append-only audit-event log (`data_compass.domain.audit`,
Prompt 2) records *that* the system or a user took an action, and when.
It is not, and must never be treated as, the mechanism that satisfies
invariant #3 (provenance). Provenance/evidence (Prompt 17) records *why
a data fact exists* and traces it to specific source occurrences; audit
events record system/user actions. A future subsystem that logs "run X
classified company Y" as an audit event has not thereby recorded
provenance for the classification -- it still needs a real evidence
record.

## 10. Consequential decisions must be auditable and reversible

Future merge, split, override, review, and classification decisions
(entity resolution, human review, taxonomy) must retain enough history
that the decision itself -- who/what made it, when, and based on what --
can be inspected later, and, where the architecture permits, reversed.
This is distinct from invariant #1 (never overwrite historical *source*
data): this invariant is about the system's own *decisions* being
equally non-destructive. The audit-event foundation introduced in
Prompt 2 is the first piece of durable infrastructure this will build on;
it is not yet sufficient on its own for full decision reversibility, which
arrives with entity resolution (Prompts 13-15) and human review
(Prompt 20).

## 11. Lifecycle transitions never happen ad hoc

Once a concept has a defined lifecycle (as processing runs do from
Prompt 2 onward), every transition must route through that concept's
single centralized transition rule (e.g.
`data_compass.domain.runs.validate_transition`) rather than being checked
or branched on with scattered status-string comparisons. This keeps
"what states can X be in, and how does it get there" answerable by
reading one place, not by auditing the whole codebase -- and is expected
to apply to future lifecycle-bearing concepts (review cases, entity
resolution decisions) the same way.

## 12. Source files are never modified, moved, or renamed (Prompt 3)

Discovery, fingerprinting, and archival are read-only with respect to
source files: no rename, move, in-place edit, metadata rewrite, filename
normalization, timestamp change, or deletion of duplicates. Preservation
happens exclusively by *copying* bytes into the immutable, content-
addressed archive (`docs/SOURCE_CUSTODY.md`); the original file, at the
user's original location, is never touched. This is stronger than
invariant #1 (which is about not overwriting *derived* representations)
-- this invariant is about the literal, physical source file on the
user's disk never being written to at all by Data Compass.

## 13. An archive copy is not "preserved" until it is verified (Prompt 3)

A copy operation returning without an OS-level error is not sufficient
evidence that a source file has been safely archived. Every archived
object's fingerprint must be checked against the expected content
identity before the copy is considered successful
(`data_compass.infra.archive_store.verify_archive_object`), and a
destination that already exists but does not match the expected digest
must be treated as an integrity problem (`ArchiveIntegrityError`), never
silently overwritten or silently accepted as "close enough."

## 14. Structural profiling never executes untrusted content, and never captures full cell content (Prompt 4)

A workbook is untrusted input by construction. Structural profiling
(`data_compass.infra.ooxml_reader`, `data_compass.services.workbook_profiling_service`)
must never execute embedded macros, evaluate formulas, or follow
hyperlinks/external references -- only their *presence* is ever recorded
(a count, never the executed result or the resolved target). No
persisted structural-profile table may hold a column capable of storing
arbitrary full cell business content; only counts, bounds, and boolean-
derived flags are recorded. Every profiling attempt must end in an
explainable `ProfileStatus` (`docs/WORKBOOK_PROFILING.md` "Profile status
model"), and a `FAILED` status must always carry at least one diagnostic
`ProfileWarning` explaining why (see `docs/DECISIONS.md` D18) -- never a
terminal failure state with no recorded reason, which would violate
invariant #2 above.
