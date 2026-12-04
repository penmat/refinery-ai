# Generic migration fallback verification

This report concerns production commit `5d60ce15958bfc3e0a48c0d50d49cc5db9dfa316`.
Historical application successes do not establish success for this implementation.

## Implementation and regression evidence

Production rules now select supported library/API/configuration shapes, without
corpus project names or canned application source replacements. Unsupported
semantics carry explicit capability gaps to the configured repair backend;
source ownership and integrity failures remain terminal. Required external checks
are frozen with the plan and remain required through follow-up plans, receipts,
resume, objective satisfaction and publication. Deterministic and model repairs
share rollback and previously passing check preservation.

The full post-review Python suite passed 1,458 tests with one skip. Two monitor
socket tests were denied localhost access by the sandbox; the elevated monitor
and repair-adapter rerun passed all 126 tests, including both denied tests and the
updated model prompts. Ruff and mypy passed. The evaluator's controlled suite
passed 21 tests, including dirty source snapshots, exact testcase identities,
input mutation, pinned instrumentation and subprocess cancellation.

Independent review found eight core defects, all reproduced and fixed before
freezing production. Evaluation review additionally fixed unpinned Mockito
instrumentation, count-only combined inventories, an inadequate H2 capability
binding, and detached subprocess ownership.

## Fresh application evaluation

Acceptance means verified Java 21/Boot 3 migrations within the declared test and
runtime scope, with security findings reported separately. Shop remains excluded
by the user's earlier decision. A build without tests is not a passing test suite.

Fresh affected-project run: `.refinery/corpus-runs/generic-affected-v1/`.
Frozen external checks: `/private/tmp/refinery-generic-verification-5d60ce1-v1/`.
The run uses full mode, Java 21 and Pi with the approved OpenRouter
`moonshotai/kimi-k2.6` configuration. Its source-file hashes and upstream revisions
are recorded separately from eventual verification outcomes.

**Status: running; no new corpus success is claimed yet.**

## Known limits

Independent checks certify their recorded behaviors, not arbitrary application
semantics. Unknown required behavior without an adequate oracle stays unverified.
Repair attempts conservatively freeze executable test bodies and test-selection
configuration; mechanical imports may change. Gradle script changes require a
revised plan/evidence because executable configuration cannot be safely classified
by the repair guard. Existing Zfile H2 files and external service behavior remain
outside the local runtime corpus scope.
