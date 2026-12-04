# Corpus Outcomes and Repairs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or superpowers:subagent-driven-development. Independent domains may use superpowers:dispatching-parallel-agents.

**Goal:** Preserve corpus review outcomes, unblock optional remediation, and compare pi repairs.
**Architecture:** Typed child-result artifact; corrections in objective planning and reconciliation; isolated retries through the existing migration engine.
**Tech Stack:** Python, Pydantic, Typer, pytest, Maven, installed pi CLI.
**Spec:** `docs/superpowers/specs/2026-12-03-corpus-outcomes-repairs-design.md`

## Global Constraints

- Original corpus run and normal checkout remain intact.
- Retain actual failure/timeout and strict full-mode completion semantics.
- Never mark a security finding fixed without sufficient fresh evidence.
- Retry only the three failed migrations with pi; verify builds/tests.

## Review Focus

- Missing, invalid or stale child result must not disguise failure or timeout.
- Preserve profile compatibility and selection of unfinished projects for retry.
- Package-scoped findings and explicit version overrides must not be mistaken for BOM remediation.
- Optional cleanup must not weaken required compatibility or dependency prerequisites.
- Retry artifacts must identify originals, selected backend and verification results.

### Task 1: Detailed corpus outcomes

Files: `corpus_run.py`, `cli.py`, focused CLI/corpus tests, README.
Interface: child emits an explicit JSON result artifact; corpus retains the typed
modernization result and original status/message, prints separate outcome counts.
- [x] Write failing tests using captured needs_review shape, failure/timeout and old profile flow.
- [x] Implement reliable result handoff, persistence and terminal summaries.
- [x] Verify corpus and mode CLI tests, document output semantics.

### Task 2: Objective reconciliation and optional cleanup

Files: modernization planner/progress/stalled/followup modules and focused tests.
Interface: existing ModernizationIntentPlan, ProjectEvidence and progress contracts.
- [x] Reproduce BOM-owned pinned dependencies and target-only pending security objectives with tests.
- [x] Correct planning/reconciliation without hiding unresolved findings; test package scope.
- [x] Reproduce required text-block follow-up, make opportunistic source cleanup optional.
- [x] Verify affected modernization tests and replay actual saved cases where feasible.

### Task 3: pi repair comparison and final verification

Files: experiment harness/artifacts outside tracked product code; diagnostic report.
Interface: existing MigrationRunner and pi repair backend with fresh run policy.
- [x] Clone the three failed repositories at their saved pre-failure checkpoints.
- [x] Rebind copies of the failed plans; run existing migration engine with pi.
- [x] Inspect real build/test results, retain logs and changes, report any blockers.
- [x] Run full Python suite, lint and types; fresh code review; commit fixes.

Completion evidence: `docs/corpus-outcomes-repairs-completion.md`. Final suite:
1,064 passed, 1 skipped; lint/types/changed-file formatting pass; review clean.
All three failed migration steps passed verification after one pi repair attempt
each, with the test-coverage limitations recorded in that report.
