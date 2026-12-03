# Optional Migration Findings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans.

**Goal:** Defer nonblocking repeated migrations to Findings and continue useful work.
**Architecture:** Persist stalled objective definitions and reapply them after fresh checks. Planning filters stalled items and preserves prerequisite safety. Existing reports transport richer objective dictionaries; the UI displays deferred work separately.
**Tech Stack:** Python/Pydantic/pytest; React/TypeScript/Vitest.
**Spec:** docs/superpowers/specs/2026-12-03-optional-migration-findings-design.md

## Global Constraints
- Never treat deferred as satisfied, bypass required/prerequisite work, alter frozen targets, or hide failed tests.
- Existing recovery, analyzer evidence requirements and final verification remain mandatory.
- Use a separate worktree; do not modify or restart user migration runs.

## Review Focus
- Required and transitive prerequisites must not be silently skipped.
- More than 13 transformations must not cause partial objectives to be deferred.
- Deferrals survive resume but retire after actual satisfaction or changed definitions.
- Final tests failing must not show completed with findings.
- Report details must explain specific targets and actions, including historical fallbacks.

### Task 1: Persist and execute best-effort progress
**Files:** modernization/progress.py, new modernization/stalled.py, workflows/modernization.py, tests/test_modernization_stalled.py, existing run tests.
**Interfaces:** progress gains defaulted stalled-objective records; helper records repeated batches and overlays blocked/deferred statuses after check_objectives. Report dictionaries gain title/target/observed/next_action.
- [x] Add failing integration tests for optional repeated items, independent continuation beyond batch limits, required/prerequisite/partial attempts, resume and final verification.
- [x] Run focused tests and verify failures reflect absent behavior.
- [x] Implement durable classification, rechecking, batch filtering and honest completion/findings.
- [x] Run modernization regression tests; commit passing task.

### Task 2: Explain deferrals and blockers in Findings
**Files:** web/monitor/src/FindingsPanel.tsx and tests, state.ts and tests; packaged assets.
**Interfaces:** existing findings objective dictionaries; add a recognized completed-with-findings reason without changing legacy outcome protocol.
- [x] Add failing rendering tests for named deferred work, expected/observed targets, next actions, and completion versus failure.
- [x] Implement headings/details and keep old reports compatible.
- [x] Run all UI tests/build and full Python suite; obtain one independent review and resolve important findings test-first.
- [x] Commit validated result and preserve worktree; no merge/push or automatic retry of spring-petclinic-rest.

Validation: 1,004 Python tests passed, one skipped; 72 UI tests passed; UI build,
Mypy (155 modules), changed-file Ruff and formatting passed. One independent review
completed; all eight important findings have regression coverage and were fixed.
Historical progress may omit the previous-attempt link when no child execution ID
was recorded. Saved root plans remain immutable; revised goals require replanning.
