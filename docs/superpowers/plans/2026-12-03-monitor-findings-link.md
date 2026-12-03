# Monitor findings link implementation plan

> **For agentic workers:** Use superpowers:executing-plans.

**Goal:** Open the report explaining completed-with-findings and review-required outcomes.
**Architecture:** Save result artifacts keyed by monitor run ID/generation, read through
the confined monitor API, and open an accessible in-page report from outcome/detail links.
**Tech Stack:** Python/FastAPI/pytest and React/Vite/Vitest.
**Spec:** docs/superpowers/specs/2026-12-03-monitor-findings-link-design.md

## Constraints and review focus

No scans, arbitrary file reads, history rewriting, or process restarts. Preserve result
identity across resumes; missing data must not look clean. Reject symlink/path escapes
and malformed/oversized reports. Switching runs must not display a stale report.

### Task 1: Persist and serve completion reports

**Files:** monitor/findings.py, monitor/journals.py, monitor/server.py,
workflows/modernization.py, modernization/runner.py, tests/test_monitor_findings.py.
- [x] Write failing end-to-end tests for completion, resume isolation, blocked outcomes,
  legacy absence, invalid identity/generation and unsafe report paths.
- [x] Save full results per run/generation before terminal events; expose a bounded,
  identity-checked GET /api/runs/{id}/findings?generation=N endpoint.
- [x] Run focused and full Python tests, lint and type checks.

### Task 2: Link outcomes to readable findings

**Files:** web/monitor/src/FindingsPanel.tsx, App.tsx, api.ts, associated tests/styles,
packaged monitor/static assets.
- [x] Write failing UI tests for opening the report, remaining issue details, limitations,
  fixed filtering, empty/missing/error states, and run switching.
- [x] Add links beside run outcomes and in review step details, loading the appropriate
  generation into a closeable region with accessible focus and source locations.
- [x] Run frontend tests/build and visually verify an isolated fixture.
- [x] Independent review, address substantive issues, record results and commit.

## Verification and review

- Regression tests were observed failing before implementing report storage/API and
  UI links, then passing after the changes.
- Independent review found stale reports after live resume, historical activity opening
  the newest execution, incomplete artifacts looking empty, and FIFO reads blocking.
  All four were reproduced with failing tests and fixed. Duplicate report writes were
  also removed.
- Final full Python suite: 984 passed, 1 skipped (215.26 seconds).
- Frontend suite: 70 passed; TypeScript and production build passed.
- Ruff lint/format checks, changed-module mypy checks, and git diff checks passed.
- Verified the packaged app in an isolated browser fixture: View findings opens the
  report, focuses its heading, shows remaining issues and source locations, and excludes
  fixed issues. Preview data was synthetic; no running project monitor was restarted.
- Missing historical reports and reports over the bounded read limit remain explicitly
  unavailable; they never appear as an empty or clean result.
