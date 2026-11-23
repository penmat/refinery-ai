# Initial analysis monitoring implementation

Approved behavior: see ../specs/2026-11-23-initial-analysis-monitor-design.md. Execute inline with TDD and one final review.

1. Reserve destination identity: add optional plan_id to resolve_intent and propagate through success, retry and blocked persistence. Test that the selected ID survives both paths.
2. Add ModernizationRunner.run_new with request parameters, early validation and ownership. Refactor execution-state preparation for reuse. Extend run_modernization_graph to collect and resolve the initial request in analyze/plan, then enter its existing loop. Test live discovery before initial collection returns; shared identity; blocked, failed and cancelled startup; usage, child correlation, and saved-plan resume. Keep existing node set and fresh verification after planning.
3. Route CLI new mode runs through run_new; keep standalone plan and --modernization-plan behavior. Test option forwarding and prove CLI status is visible before resolver runs.
4. Run backend suite, lint and type checks, existing frontend state/graph tests as available, fresh review, then commit and integrate locally according to the user's established workflow.

Review focus: no pre-graph expensive analysis; one identity/journal through failure and migration; no duplicate writers; no source edits before apply validation; existing resume/digest protections; no lost planner usage events.

## Implementation and verification

Implemented `run_new` and the reserved destination ID in the existing graph. CLI fresh mode runs now enter the graph immediately; standalone planning and saved-plan runs retain their existing entry points. Initial failure/cancellation is visible before a plan exists; destination validation blocks remain in the same journal. Initial planning records token usage from returned AI messages, including invalid structured responses.

One fresh review identified missing-path validation and real planner usage recording. Both were reproduced with failing tests and fixed. A missing repository remains absent. The actual destination planner now feeds the existing usage sink. The graph keeps its three node identities and retains the pre-existing fresh analysis pass after destination planning; no drift or resume checks were removed.

Frontend graph/state/App regression checks: 23 passed. The CLI/live-journal integration uses the real workflow and journal reader with controlled analysis/provider responses; no external analyzers, provider calls or application migrations were launched for this monitoring change.

Final verification: 759 backend tests passed, 1 skipped; 23 frontend tests passed; changed Python files passed Ruff and strict mypy; `git diff --check` passed. The two review findings are fixed with regressions. No review findings deferred.
