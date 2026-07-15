# Project Charter

## What Data Compass is

Data Compass is a marketing intelligence system. Its purpose is to
transform years of fragmented, manually-organized marketing research and
marketing data into a trusted, traceable, structured **Marketing
Intelligence Foundation**.

That foundation will eventually power a Phase 2 application delivering:

company intelligence, market segmentation, geographic intelligence,
company-type analysis, industry analysis, HSN and trade intelligence,
competitor-customer intelligence, lead and prospect intelligence, dynamic
segmentation, marketing prioritization, confidence-based system inference,
dashboards, KPIs, search, filtering, and analytics.

Phase 1 (this repository, prompts 1–22) builds the data foundation that
Phase 2 will consume. Phase 1 does not build Phase 2's user interface.

## What Data Compass is not

Data Compass must not become:

- a manufacturing ERP;
- an inventory system;
- a procurement system;
- a production system;
- an MES (manufacturing execution system);
- a QC (quality control) system;
- an engineering system;
- a general operational ERP.

If a future request would push the system toward any of the above,
treat that as a signal to stop and clarify scope before proceeding.

## Core data philosophy

These principles govern every subsystem built in Phase 1. They are
elaborated with concrete rules in `docs/DATA_INVARIANTS.md`.

1. **Never overwrite the historical truth.** Original source files and
   values are preserved; cleaning/normalization/classification create new
   layers, not silent replacements.
2. **Never silently discard data.** Every source record ends up in an
   explainable state.
3. **Always preserve provenance.** The system must always be able to
   answer "where did this information come from?"
4. **Preserve historical segregation.** Years of manual human
   classification (by country, company type, HSN code, importer type,
   folder, filename, worksheet, etc.) are valuable intelligence and must
   coexist with system-generated classifications, not be discarded by them.
5. **One real-world company may have many source occurrences.** A
   spreadsheet row is not assumed to be a unique company.
6. **Uncertainty must be represented, not forced away.** Confidence,
   conflicting evidence, ambiguous mappings, and reversible decisions are
   first-class concepts, not edge cases to paper over.

## Relationship to Phase 2

Phase 1 is exclusively about compiling, preserving, organizing,
normalizing, reconciling, and preparing data. Phase 2 (a separate,
future body of work) is the user-facing application built on top of this
foundation. Nothing in Phase 1 should assume or hard-code Phase 2's UI,
API shape, or feature set beyond what is documented here as a target
capability list.
