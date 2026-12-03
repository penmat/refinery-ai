# Coverage Summary Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Move initial coverage between project progress and modernization score and remove it from Analyze.

**Architecture:** App supplies the existing selected coverage result to ProgressSummary, which renders the existing component between its version table and Scorecard. Remove the Analyze node/detail rendering and coverage-only graph sizing. Preserve collection and selection behavior.

**Tech Stack:** React, TypeScript, Vitest, Vite.

**Spec:** User instruction on 2026-12-03: “No need for a mockup, just implement it. Move the coverage between project progress and modernization score and remove it from Analyze.” The user opted out of further design questions.

## Global Constraints

- Retain initial, once-only semantics and explicit pending/unavailable/zero states.
- No collection, migration, score, or trend behavior changes.
- Work in a separate managed worktree; do not interrupt active migrations.

## Review Focus

- Coverage must appear for both profile and modernization workflows without selecting Analyze.
- Removing node/detail copies must not leave a duplicate or oversized Analyze node.
- Streaming updates must keep the top summary current; historical absence remains unavailable.
- Initial measurements must not be presented as final coverage or a coverage delta.
- Narrow screens must retain both metrics and the reason without truncation.

### Task 1: Relocate coverage presentation

**Files:** `web/monitor/src/{App,ProgressSummary,InitialTestCoverage,WorkflowGraph}.tsx`, their existing tests, `web/monitor/src/styles.css`, packaged monitor assets.

**Interfaces:** `ProgressSummary({ events, coverage }: { events: MonitorEvent[]; coverage: CoverageResult })` consumes `selectInitialCoverage(state, children)`. Coverage collection and selector remain unchanged.

- [x] Update App integration tests to assert coverage inside Modernization progress, following the JDK table and before Modernization score, and absent from Analyze details. Update graph regression to require Analyze without coverage. Add summary pending-to-available/unavailable rendering checks.
- [x] Run `npm --prefix web/monitor test -- --run`; expect failures from missing summary coverage and existing Analyze coverage.
- [x] Move rendering, simplify the coverage component's unused compact mode, and style a wrapping summary row with the note “Measured once before migrations.” Restore normal Analyze dimensions.
- [x] Run the full monitor suite and production build/typecheck; expect all passing. Inspect the combined rendered summary at desktop and narrow widths.
- [x] Commit, obtain one independent review, address important findings with regression tests, and keep the worktree for review.

## Validation

Baseline: 61 UI tests passed. Relocation regressions failed first (four failures),
then all 62 UI tests passed. Production build and TypeScript checks passed.
The built UI was visually inspected with parking-api journals at desktop and
600px width: JDK 9 → 21, initial line 67% / branch 22%, then modernization score.
Independent review found no actionable issues and declined no judgments.
Collection, selector, and backend code are unchanged. Worktree kept for review;
no merge, push, or running migration changes are part of this request.
