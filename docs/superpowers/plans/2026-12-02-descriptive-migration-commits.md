# Descriptive migration commits implementation plan

> **For agentic workers:** Use superpowers:executing-plans. Track steps below.

**Goal:** Make checkpoint history identify target components and versions.
**Architecture:** A pure formatter consumes RecipeRecommendation and the existing
optional title at GitWorktreeManager.checkpoint. Subjects use structured target data;
bodies retain the recipe, rationale, and sorted options. Existing no-change behavior stays.
**Tech Stack:** Python, pytest, Git.
**Spec:** docs/superpowers/specs/2026-12-02-descriptive-migration-commits-design.md

## Global Constraints

No history rewriting, schema changes, new dependencies, or running-process changes.
Do not invent previous versions or imply every conditional recipe changed a file.

## Review Focus

Missing options must retain fallback subjects. Different families must differ in
history. Non-version options must not be mislabeled. Existing explicit Java titles
must survive. Unchanged trees must not acquire empty commits. Cover these in Task 1.

### Task 1: Format and persist descriptive checkpoint messages

**Files:** Create src/refinery_ai/migrations/commit_messages.py; modify
src/refinery_ai/migrations/worktrees.py and tests/test_migration_worktrees.py.
**Interfaces:** format_commit_message(step: RecipeRecommendation, title: str | None) -> str.

- [x] Add real Git checkpoint tests for Boot, two family overrides, framework preparation,
  dependency/plugin/parent upgrades, relocation, fallback, bodies and no-change checkpoints.
- [x] Run tests/test_migration_worktrees.py and confirm missing detail failures.
- [x] Implement the formatter and call it from checkpoint; normalize subject whitespace.
- [x] Run focused tests, full pytest suite and lint/type checks appropriate to changed code.
- [x] Review, commit and retain the isolated worktree for integration.


## Execution record

- Baseline: 4 checkpoint tests passed.
- RED: 15 new message cases failed for missing subjects/bodies; 5 other cases passed.
- GREEN: all 20 checkpoint tests passed.
- Changed-file Ruff lint/format and mypy checks passed.
- Fresh independent review: no critical or important findings. Minor deferred:
  options are asserted present, but alphabetical option ordering is not explicitly tested.
- Existing parking-api history is outside this change; future checkpoints use the new formatter.
- First full suite: 929 passed, 1 skipped, 6 AI-repair tests failed because the new
  worktree lacks an API key. All 93 AI-repair tests passed with OPENAI_API_KEY=test-placeholder.
  A full configured rerun follows; no real credentials are needed for these mocked clients.

- Full configured suite: 935 passed, 1 skipped in 182.93 seconds.
