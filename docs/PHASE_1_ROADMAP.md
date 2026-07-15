# Phase 1 Roadmap (Fixed, 22 Prompts)

This roadmap is fixed. Do not implement a later prompt's subsystem while
working on an earlier one. Repair iterations within a prompt's own
objective (bug fixes, test fixes, doc corrections discovered while
finishing that prompt) do not create new roadmap prompts and do not get
their own ledger entry — only the prompt's final, accepted state does.

| Prompt(s) | Objective |
|---|---|
| 1–2 | Foundation and architecture |
| 3 | Source archive and file registry |
| 4–5 | Workbook discovery and structural profiling |
| 6–7 | Lossless raw ingestion |
| 8–9 | Schema discovery and semantic mapping |
| 10 | Historical segregation preservation |
| 11–12 | Cleaning and normalization |
| 13–15 | Entity resolution and deduplication |
| 16 | Multi-dimensional taxonomy and classification |
| 17 | Evidence, provenance, and lineage |
| 18–19 | Intelligence and confidence engine |
| 20 | Human review and exception management |
| 21 | Validation, reconciliation, recovery, portability hardening, backup/restore hardening, full-system hardening |
| 22 | Final compilation, end-to-end acceptance, and Phase 2 handoff |

## Status

- **Prompt 1 of 22 — COMPLETE.** See `docs/IMPLEMENTATION_LEDGER.md` for
  what was actually built and the acceptance checklist result.
- **Prompt 2 of 22 — COMPLETE.** Core domain contracts (processing runs,
  lifecycle state machine, audit events), storage boundaries, transaction
  policy, and schema-migration hardening. See
  `docs/IMPLEMENTATION_LEDGER.md`.
- Prompts 3–22 are not started. Do not begin Prompt 3 without explicit
  instruction, even if it seems like a natural continuation.
