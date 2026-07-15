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
