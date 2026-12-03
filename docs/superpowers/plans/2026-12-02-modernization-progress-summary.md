# Compact Progress Summary Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement task-by-task.

**Goal:** Show starting/current project versions and comparable modernization scores.
**Architecture:** Retain analyzer results from each evidence pass, score them together using the existing assessment engine, and journal the summary. A compact React component consumes completed analysis events and reuses expandable score details.
**Tech Stack:** Python/Pydantic, React/TypeScript, pytest/Vitest.
**Spec:** docs/superpowers/specs/2026-12-02-modernization-progress-summary-design.md

## Global Constraints
- No extra external analyzer scans or scoring formula changes.
- Keep observed measurements visible during in-flight work; missing completed measurements stay missing.
- Preserve baseline across resume; do not compare incompatible scoring profiles.
- Rebuild packaged static assets.

## Review Focus
- Partial/unavailable analyzers cannot masquerade as complete scores (Task 1).
- Mixed module versions cannot appear uniformly upgraded (Tasks 1/2).
- Missing latest score cannot silently reuse an earlier score (Task 2).
- Resume and streaming updates cannot reset the baseline (Task 2).
- Legacy profile events remain readable (Task 2).

## Task 1: Journal complete analysis summaries
Files: modernization/evidence.py, monitor/models.py, workflows/modernization.py, tests/test_modernization_evidence.py, tests/test_modernization_monitor.py.
Interface: ProjectEvidence.assessment_score: AssessmentScore | None; AnalysisSummary.module_versions: dict[str, dict[str, str | None]].
- [x] Add failing tests for minimal scoring, combined full evidence with no repeated external scans, and event propagation.
- [x] Run targeted pytest tests and observe failures.
- [x] Retain analyzer results and use the existing engine with retained results and optional analyzers disabled to compose a score. Emit score/module versions in completed analysis events.
- [x] Run targeted tests, lint and type checks.

## Task 2: Render compact summary
Files: new web/monitor/src/ProgressSummary.tsx and tests; Scorecard.tsx/tests, App.tsx, state.ts, styles.
Interface: ProgressSummary({events: MonitorEvent[]}); optional Scorecard baseline/current overrides preserve missing readings.
- [x] Add failing tests for initial/current values, streaming/resume, missing latest values, mixed module versions, and incompatible scores.
- [x] Run Vitest and observe failures.
- [x] Render starting/current version rows and existing expandable score details from first/latest completed analyses; show last-observed timestamp.
- [x] Run frontend tests/typecheck/build, backend suite, and review diff.

## Execution ledger
Ruling: Continue in the current checkout under the user's existing permission after managed worktree creation failed again. Preserve the earlier fix and unrelated files. Git metadata writes are blocked, so leave changes uncommitted.
Ruling: Implement inline; the approved design authorizes this small, coupled change without another process-choice prompt.

Task 1: complete — 54 focused backend tests passed, including same-pass combined scores and no repeated external scans.
Task 2: implemented — 47 frontend tests passed; TypeScript and production build passed. Full-suite verification and final review pending.
Ruling: Fix comparison fingerprints to exclude observed dependency inventories, findings, and their latest advisory timestamp; retain actual analyzer configuration and versions. Otherwise any dependency upgrade prevents the requested score delta. The scoring formula is unchanged; comparisons spanning the old/new fingerprint scheme conservatively suppress deltas.
Verification: repository lint passed; mypy passed for 154 source files; changed Python formatting passed.

Final review: independent reviewer identified five important edge cases, all addressed in one test-first fix pass.
- Fixed overall CLI comparisons when measured categories change: test_missing_category_suppresses_overall_improvement RED→GREEN.
- Fixed misleading remaining-deduction labels when current scores are absent: Scorecard missing-current regression RED→GREEN.
- Shared per-module observations through AnalysisSummary.from_snapshot for profile and modernization workflows: mixed-module profile CLI regression RED→GREEN.
- Kept a Spring Boot row for positive detection with unknown version: unknown-Boot UI regression RED→GREEN.
- Corrected missing-endpoint wording when intermediate scores exist: missing-endpoint UI regression RED→GREEN.
Final focused verification: 49 backend tests passed; 50 frontend tests passed; packaged production build passed. Full suite pending.

Final verification: 896 backend tests passed, 1 skipped. Two tests could not bind localhost sockets under the sandbox: test_occupied_port_has_clear_error_and_no_journal_writes and test_ctrl_c_closes_an_open_event_stream (tests/test_monitor_cli.py). These are the same environment failures observed before this feature. All 50 frontend tests pass; production bundle rebuilt; repository lint and mypy (155 files) pass. Existing formatting-only differences in tests/test_assessment.py were left untouched; other checked changed Python files pass formatting. No deferred review findings. Changes remain uncommitted because Git metadata writes are blocked; existing processes untouched.
