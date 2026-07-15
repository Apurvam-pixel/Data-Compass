# CLAUDE.md — Instructions for Future Claude Code Sessions

This file is the entry point for any future Claude Code (or other AI
coding assistant) session working on Data Compass. Read it first, every
time, before changing anything.

## Before you touch any code

1. Read `docs/PROJECT_CHARTER.md` — what Data Compass is and is not.
2. Read `docs/ARCHITECTURE.md` — the layered architecture and portability
   model.
3. Read `docs/DATA_INVARIANTS.md` — the non-negotiable data-handling rules
   (never overwrite history, never silently discard data, always preserve
   provenance, etc.).
4. Read `docs/IMPLEMENTATION_LEDGER.md` — what has actually been built so
   far, prompt by prompt. This is the ground truth for "what exists,"
   not this file and not chat memory.
5. Read `docs/DECISIONS.md` — key engineering decisions and their
   rationale (e.g. why SQLite, why JSON config instead of TOML).
6. Read `docs/PHASE_1_ROADMAP.md` — the fixed 22-prompt roadmap and which
   prompt comes next.
7. Read `docs/DOMAIN_VOCABULARY.md` — canonical meaning of every domain
   term (workspace, processing run, source file, master entity,
   classification, evidence, review case, etc.). Never redefine a term
   that already has a definition there; reconcile instead.
8. Read `docs/CAPABILITY_BOUNDARIES.md` — the responsibility boundaries
   and forbidden shortcuts for every future subsystem (source archive,
   ingestion, entity resolution, taxonomy, evidence, intelligence, human
   review, validation/recovery). Do not let one subsystem's prompt absorb
   another subsystem's responsibility.
9. Inspect the existing code and tests under `src/` and `tests/` before
   changing anything. Do not assume; verify.

## Hard rules

1. **Preserve backward compatibility** unless a migration is an explicit,
   intentional, documented part of the current task.
2. **Never silently delete source data.** Every discovered source record
   must have an explainable state (processed / excluded with reason /
   quarantined / awaiting review / failed with recorded error).
3. **Never destroy provenance.** Lineage (source file → workbook →
   worksheet → row) must remain traceable once later prompts introduce it.
4. **Never commit real confidential datasets or secrets.** Check
   `.gitignore` covers any new data-bearing directories you introduce.
5. **Run the test suite after every change**:
   `python -m unittest discover -s tests` (zero dependencies) or
   `pytest` if the `dev` extra is installed.
6. **Update documentation when architecture changes.** If you add a new
   subsystem, layer, or storage table, reflect it in `ARCHITECTURE.md`
   and, if it changes a rule, in `DATA_INVARIANTS.md` or `DECISIONS.md`.
7. **Update `docs/IMPLEMENTATION_LEDGER.md`** after completing a roadmap
   prompt — one entry per completed prompt, not per bug-fix iteration.
8. **Do not implement future roadmap phases early.** If you are on
   Prompt N, do not build Prompt N+2's subsystem "while you're at it."
   Repair iterations within the current prompt's objective do not count
   as new prompts and do not get their own ledger entry.
9. **Do not assume network access.** PyPI, GitHub, and any other remote
   service may be unavailable in the environment you are running in.
   Application code must never depend on them at runtime. Test/dev
   tooling may use them opportunistically but must degrade gracefully
   (see `docs/DECISIONS.md` for how Phase 1 handled a sandbox with no
   PyPI access).

## Where things live

- Application code: `src/data_compass/`
- Tests: `tests/unit/` and `tests/integration/`
- Documentation: `docs/`
- The Data Compass *workspace* (actual marketing data, database, logs,
  exports) is **not** part of this repository. It lives at a
  user-configured location outside the repo — see
  `docs/PORTABILITY_AND_RECOVERY.md`.

## Current status

See `docs/IMPLEMENTATION_LEDGER.md` for the authoritative, up-to-date
status. As of this writing, Phase 1 Prompt 1 of 22 (foundation and
architecture) is complete. No data-processing subsystems exist yet.
