# Objective Reconciliation Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Stop obsolete maintenance retries and report original security advisories using current evidence.
**Architecture:** Extend check_objectives in modernization/progress.py and reconcile historical limitations in workflows/modernization.py. Preserve saved plan schema and graph topology.
**Tech Stack:** Python, Pydantic, pytest.
**Spec:** docs/superpowers/specs/2026-11-23-objective-reconciliation-design.md

## Global Constraints

- Immutable saved plans; final build/tests remain required.
- Complete evidence and current verified receipt required for removal.
- No new repair recipes or dynamic replanning.

## Review Focus

- Partial/outdated scans never prove absence.
- A coordinate present in another module remains pending.
- A version change alone never clears an advisory.
- Generic limitations and new advisories remain visible.
- Existing saved plans load with unchanged digest.

### Task 1: Reconcile progress and reporting

**Files:** src/refinery_ai/modernization/progress.py, src/refinery_ai/workflows/modernization.py, tests/test_modernization_progress.py, tests/test_modernization_run.py.
**Interfaces:** check_objectives(intent, evidence, receipts) -> list[ObjectiveProgress] remains unchanged. Add a helper for reporting current security limitations from intent and progress.

- [x] Add regression tests for optional JAXB removal/replacement and every evidence guard; assert satisfied only with complete baseline/current scan, no remaining declaration/owner/inventory entry, and green current receipt.
- [x] Add advisory tests: clear fixed/removed/withdrawn originals; retain same-ID findings at a new version; distinguish another package; retain unverified warnings on incomplete evidence.
- [x] Run targeted tests and confirm failures reflect current bugs.
- [x] Implement minimal reconciliation and report filtering, preserving unrelated limitations.
- [x] Add/run workflow regressions proving no obsolete child batch, final verification required, current warnings retained, old warnings omitted, and plan digest unchanged.
- [x] Run targeted tests, full suite, and lint; review and commit.

## Verification and review outcome

- Regression tests reproduced the original progress/reporting bugs before implementation.
- Independent review identified declared-but-unscanned packages and interrupted-child failure reports; both have failing-then-passing regression tests.
- Final targeted suite: 33 passed. Full suite: 797 passed, 1 skipped. Ruff and git diff --check passed.
- Existing Petclinic saved plan/progress load unchanged; unrechecked limitations remain intact.
- Ruling: only Maven currently provides enough coverage for the new absence proofs. Other build systems retain unverified warnings/pending targets; this may conservatively defer genuine removals until coverage improves.
- Deferred minor: surviving originals can appear in both objective warnings and fresh-findings warnings; the latter's generic wording describes them as newly detected. No active warning is suppressed by this duplication.
