# Analysis progress implementation

Approved design: ../specs/2026-11-20-analysis-progress-design.md

Implement inline, with a fresh review at completion.

1. Add regression tests for journal updates visible before collection returns, execution correlation, and observer cleanup. Add frontend tests for progress without additional visits, terminal clearing, replay, and new generations.
2. Add `capture_progress(sink)` and `report_progress(message)` in `refinery_ai.progress`, using a scoped context variable. Extend MonitorEvent/ProfileReporter with lifecycle `progress` and optional `progress_message`. Capture progress in observed modernization/profile nodes.
3. Publish fixed messages at repository discovery, inspector dispatch, SonarQube startup/readiness/scanner/results, CodeGraph indexing, and final build verification. Do not publish raw errors or polling chatter.
4. Preserve lifecycle semantics in frontend reduction; display current progress on workflow nodes and message text in Activity history. Test rendering through the real graph component.
5. Run backend/frontend tests, lint, typing and production build. Inspect a monitor preview with recorded progress. Review the final diff and resolve findings before local-main integration.

Review focus: stale progress after terminal events, execution/generation isolation, replay duplication, nested callback cleanup, journal visibility while work is still running.

## Execution record

- Implemented and observed failing-to-passing regression tests for scoped progress, live journal visibility, inspector/SonarQube/CodeGraph milestones, interrupted analysis recovery, and graph rendering.
- Frontend: 34 tests passed; production build and type checking passed. Backend typing passed for all nine changed modules.
- Browser preview showed the current SonarQube activity on the analyze node and retained timestamped stage history.
- Fresh independent review found no blocking issues.
- Ruling: use existing Activity history rather than recipe-style inline history, since stages are activity within one analysis invocation, not migration attempts.
- Full backend suite: 631 passed, 1 skipped. Ruff and mypy checks passed. Bundled frontend rebuilt successfully.
