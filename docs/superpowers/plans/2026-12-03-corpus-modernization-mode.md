# Corpus Modernization Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run existing corpora with `--mode full --target-java 21`.

**Architecture:** Reuse CorpusRunner's clone, scheduling, subprocess and reporting
flow. Select either an ordered profile pipeline or one modernization run. The
existing `run` command owns full-mode behavior.

**Tech Stack:** Python, Typer, Pydantic, pytest.

**Spec:** `docs/superpowers/specs/2026-12-03-corpus-modernization-mode-design.md`

## Global Constraints

- Work only in this managed worktree; preserve the original checkout and processes.
- Preserve profile defaults and pipelines, selection, concurrency and repair flags.
- Reject mode/profile ambiguity before cloning; Java targets must be at least 8.
- Do not run network-backed corpus migrations during implementation.

## Review Focus

- Target-only commands must use recommended mode without the default profile.
- Mode without a target, unknown modes, invalid targets and profile conflicts fail early.
- Failed or timed-out modernization is reported as unsuccessful and remains retryable.
- Full-mode summaries must identify the requested target without invented profile data.
- Project selection and repair options must survive the new dispatch path.

### Task 1: Add mode-based corpus execution and CLI

**Files:** `src/refinery_ai/corpus_run.py`, `src/refinery_ai/cli.py`,
`tests/test_corpus_run.py`, `README.md`, `utils/run-full-java21-corpus`.

**Interfaces:** CorpusRunner accepts optional `mode: ModernizationMode | str | None`
and `target_java: int | None`. CorpusRunResult adds mode and target_java; profile
becomes nullable for mode runs. Existing project/profile result fields retain their
meaning. CLI accepts `--mode` and `--target-java` and retains the default profile
only when neither mode nor target is supplied.

- [x] Add tests covering real CLI-to-runner dispatch with subprocess boundaries
      stubbed: full/21, target-only recommended, selection, repair flags and summary.
- [x] Add parameterized validation tests for missing target, invalid mode, Java <8,
      and mode/target with profiles; add failed/timed-out child reporting tests.
- [x] Run corpus tests and confirm new cases fail for missing functionality.
- [x] Implement CLI validation and runner target selection, command flags and summary.
- [x] Run corpus tests; expect all pass. Add README commands and convenience script.
- [x] Run the full pytest suite, Ruff checks/format check and mypy; inspect results.
- [x] Review the complete change with a fresh reviewer, resolve material findings,
      commit and provide the runnable command from this worktree.

## Verification

New tests first failed for missing mode/target support (17 failed, 19 existing
passed), then all 36 corpus tests passed. The full suite using locked dependencies
and a placeholder credential for mocked AI clients passed: 1,021 passed, 1 skipped.
Ruff lint and mypy (161 source files) passed. Changed Python files pass formatting;
the full-tree format check reports the same 26 files as the baseline commit.
The actual CLI help exposes both flags. Shell syntax and executable permissions
were checked for the shortcut. No live corpus migration was launched.

Fresh review found no functional issues; its utility executable-bit observation
was addressed. Implementation remains in the managed feature worktree.
