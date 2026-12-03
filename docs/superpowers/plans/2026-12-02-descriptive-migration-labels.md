# Descriptive migration labels implementation plan

> **For agentic workers:** Use superpowers:executing-plans.

**Goal:** Make migration cards identify their component and target version.
**Architecture:** Shared Python label formatter used by commits, events, and progress.
Existing monitor name fields carry the label through to React. CSS wraps history labels.
**Tech Stack:** Python/pytest; React/Vite/Vitest.
**Spec:** docs/superpowers/specs/2026-12-02-descriptive-migration-labels-design.md

## Global Constraints

Preserve string-only callers, existing journal schemas, commit subjects, and older
journals. Do not rewrite existing runs or restart processes.

## Review Focus

Multiple steps with one recipe but different options must remain distinct. Summary,
history and planned labels must agree. Missing options retain existing fallback.
Long Maven coordinates must remain visible inside a narrow card. Keep commit tests green.

### Task 1: Share structured migration labels through monitor producers

**Files:** migrations/labels.py, migrations/commit_messages.py, migrations/runner.py,
migrations/step_execution.py, migrations/events.py, monitor/migration_details.py,
workflows/profile.py, workflows/modernization.py, tests/test_monitor_migration_labels.py.
**Interfaces:** migration_display_name(recipe: str | RecipeRecommendation, *, title: str | None = None) -> str.

- [x] Add failing tests for structured names through profile plan events, child events,
  run summaries and history; test progress labels and legacy string fallbacks.
- [x] Extract shared formatter, retaining commit fallbacks; pass full steps at all producers.
- [x] Run focused tests and existing commit regressions, then full Python suite.

### Task 2: Show complete names in graph history

**Files:** web/monitor/src/styles.css, packaged monitor/static assets.
- [x] Wrap long history labels without widening cards; preserve scrolling.
- [x] Run frontend tests and build, visually verify representative labels in a local fixture.
- [x] Request independent review; run lint/type checks and commit verified work.


## Verification

- Baseline: 24 monitor-label and commit tests passed.
- New coverage: three regressions failed before the shared formatter, plus a full-mode
  parent-plan test reproduced dropped options at the modernization producer.
- Focused suite: 66 passed; final monitor label suite: 8 passed.
- Full Python suite: 939 passed, 1 skipped with dummy credentials for mocked AI clients.
- Frontend: 54 tests passed; production build and type checks passed.
- Changed Python files passed Ruff and mypy.
- Browser fixture verified complete Tomcat, Netty, and Maven plugin targets inside
  narrow cards, plus history expansion and scrolling.
- Independent review found no blocking issues. Applied its small wrapping improvement
  to detail content as well, so long identifiers do not force horizontal overflow.
- Existing saved labels are retained; rich names apply to newly recorded events.
