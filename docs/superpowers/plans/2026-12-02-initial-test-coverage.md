# Initial Test Coverage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Show initial measured line/branch coverage in Analyze with no additional instrumentation after the first baseline attempt.

**Architecture:** A coverage service owns the durable attempt and invocation-only build configuration. Baseline execution publishes its result through migration events and monitor run summaries. Analyze reads the initial result from the parent run's children, independently of later analysis visits.

**Tech Stack:** Python/Pydantic/pytest, JaCoCo XML, Maven/Gradle, React/TypeScript/Vitest.

**Spec:** `docs/superpowers/specs/2026-12-02-initial-test-coverage-design.md`

## Global Constraints

- Use the existing first baseline test run, in its disposable worktree.
- Render measured values as `Line coverage: 62%` and `Branch coverage: 38%` for those inputs.
- No trends, comparisons, coverage targets, or generated tests.
- Persist the attempt before execution; retries, resume, later migrations, and final verification add no coverage instrumentation.
- Do not persist coverage configuration in application build files.
- Unavailable and zero-denominator measurements are distinct from measured 0%.
- Keep the original checkout and its running processes undisturbed.

## Review Focus

- Multi-module/aggregate overlap must not double-count counters (Task 1).
- Stale, malformed, missing, or symlinked reports must not produce plausible numbers (Task 1).
- An interrupted first attempt must not cause coverage to run again on resume (Task 2).
- A failed or unsupported instrumented command must preserve meaningful baseline verification (Task 2).
- Later analysis visits, reload, historical journals, and a run with no baseline must display honest states (Task 3).

### Task 1: Coverage measurement and temporary build configuration

**Files:** Create `src/refinery_ai/test_coverage.py` and `tests/test_test_coverage.py`.

**Interfaces:** Produce `InitialTestCoverage`, a serializable result with status (`pending`, `available`, `unavailable`), nullable line/branch percentages, and reason. Produce helpers to prepare an invocation-only coverage command and collect its fresh XML result. The ordinary verification command remains unchanged.

- [x] Write parser tests for 62/38, weighted module totals, zero covered counters, absent branches, missing/malformed reports, stale inputs, symlinks, and aggregate overlap.
- [x] Run the focused tests and observe their expected failures.
- [x] Implement counter parsing and validation. Discover eligible module reports without silently accepting incomplete module coverage.
- [x] Add failing command tests for Maven wrappers/nested roots and temporary Gradle init scripts. Assert source build files are unchanged and the original command remains usable without instrumentation.
- [x] Implement pinned JaCoCo preparation/reporting with temporary configuration, preserving test JVM arguments. Unsupported configurations return an explicit reason.
- [x] Run `python -m pytest --no-cov tests/test_test_coverage.py`; require all tests passing, then commit.

### Task 2: One-time baseline execution, durable result, and monitor transport

**Files:** Modify `src/refinery_ai/migrations/baseline.py`, `src/refinery_ai/migrations/events.py`, `src/refinery_ai/monitor/models.py`, and `src/refinery_ai/monitor/journals.py`; extend `src/refinery_ai/test_coverage.py`. Test in `tests/test_test_coverage.py`, `tests/test_migration_runner.py`, and `tests/test_monitor_journals.py`.

**Interfaces:** Migration and monitor events gain optional `initial_test_coverage: InitialTestCoverage`; run summaries expose that same optional result. The coverage service uses safe state paths keyed by parent invocation run ID, falling back to the standalone migration run ID. It records a durable attempted/unavailable marker before starting instrumentation and then saves the final result.

- [x] Add failing tests showing only the first baseline command is instrumented across JDK retries, child migrations, failed attempts, and reconstructed/resumed execution.
- [x] Add failure tests for unsupported build commands, unavailable coverage tooling, and interruption; ordinary baseline outcomes remain meaningful and no second coverage attempt occurs.
- [x] Run the focused tests and verify the failures exercise absent behavior.
- [x] Integrate claim/prepare/collect into baseline execution, collecting before workspace rollback. Publish pending and final results on real baseline events; preserve attempt state even when the process fails.
- [x] Add journal round-trip tests for available/unavailable results and compatibility with old events. Implement typed event and run-summary propagation.
- [x] Run `python -m pytest --no-cov tests/test_test_coverage.py tests/test_migration_runner.py tests/test_migration_recovery.py tests/test_monitor_journals.py`; require all tests passing, then commit.

### Task 3: Analyze presentation and packaged UI

**Files:** Modify `web/monitor/src/state.ts`, `web/monitor/src/WorkflowGraph.tsx`, `web/monitor/src/App.tsx`, and `web/monitor/src/styles.css`; create `web/monitor/src/InitialTestCoverage.tsx` and its test. Extend `web/monitor/src/App.test.tsx` and `web/monitor/src/WorkflowGraph.test.tsx`; rebuild `src/refinery_ai/monitor/static/`.

**Interfaces:** Add the TypeScript coverage result to `MonitorEvent` and `Run`; a shared selector chooses the initial child result. A shared coverage component renders the two readings and concise unavailable/pending reasons in Analyze node/details, separately from score comparisons.

- [x] Add failing tests for exact 62%/38% labels, 0%, partial availability, historical absence, awaiting-baseline state, and preservation through later analysis visits and snapshot reload.
- [x] Run the focused Vitest tests and observe expected failures.
- [x] Implement the shared selector/component and integrate Analyze node/details. Adjust node sizing to keep coverage visible without overlap.
- [x] Run monitor tests, typecheck, and production build; inspect the rendered Analyze view if browser tooling is available without disturbing running services.
- [x] Run Python lint/format/type checks and the relevant regression suite; resolve new failures and record any pre-existing failures separately.
- [x] Use the Superpowers review and verification workflows, address findings, and commit the final changes including packaged assets. Keep the isolated worktree for review; do not merge into the original checkout.

## Execution

Native execution is recommended: these three tasks share a small set of interfaces, and one implementer can carry them through with a final independent branch review. No deployment, merge, or application test generation is part of this plan.

## Completion evidence

Implemented in the isolated managed worktree; the original checkout was not modified.
Independent review identified seven important findings, all addressed in one test-driven
fix pass: Maven JVM fork accumulation, branchless module totals, central Gradle module
discovery, overlapping reports, unknown XML encodings, unrelated corrupt journals,
and resumed-generation pending state. No findings were deferred.

Final validation: 953 Python tests passed, 1 skipped; 61 UI tests passed;
production build, mypy (157 files), Ruff lint, changed-file formatting, and
`git diff --check` passed. The full Python suite used a non-secret placeholder
API credential for mocked client construction and permitted localhost sockets.
Repository-wide formatting still reports the same 27 unchanged files as the base.
Real isolated Maven and Gradle runs verified coverage, including separate JVM forks
and centrally configured Gradle subprojects. Analyze node and details were visually
checked with the 62% / 38% fixture. The worktree is retained without merge or push.
