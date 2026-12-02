# Validation bridge and monitor follow-through

User authorized fixing parking-api's missing validation dependency, blank monitor graph, inaccurate needs_review node status, and generic child failure reporting, then merging into local main.

The saved failed child upgraded the Boot parent to 2.7.18 but failed compilation on javax.validation imports. Add the exact selected Boot validation starter conditionally on attributed source usage before changing the parent. This keeps projects without validation usage untouched. Test the real recipe against a temporary archive of parking-api, never its active checkout.

Propagate the failed child step message and a bounded ANSI-stripped compiler error excerpt into the outer result, whose terminal monitor events already carry that message. Treat needs_review as attention in the monitor. Investigate graph disappearance against real rendering behavior; keep graph nodes unchanged and preserve history.

Use regression tests first, independent review, frontend tests/build, backend full suite, and merged-main verification. Preserve unrelated files and running processes.

## Validation evidence

The real PrepareJavaFramework recipe ran against a temporary git archive of parking-api at its post-tooling revision. It added spring-boot-starter-validation without an explicit POM version under the exact 2.7.18 Boot parent. Maven clean test succeeded: 22 tests, no failures/errors/skips. Temporary logs: /var/folders/z9/0q9n0rrd5x3b75fsrcn32c0h0000gn/T/parking-bridge-icta9imj. The active parking-api checkout was not modified.

## Monitor root cause and review

Controlled React Flow nodes were recreated on every parent update without measured dimensions or an onNodesChange handler. React Flow hid the replacements awaiting measurement. A real React Flow regression reproduced a visible measured node becoming hidden after an event update. Retain dimensions emitted by onNodesChange, including recovery from an initially zero-width layout. Run selection remounts graph state as before.

Frontend verification: 41 tests pass, TypeScript and production build pass. Independent backend and frontend review found no important or critical issues. Minor follow-up test opportunity: parameterize compiler excerpt tests for ANSI removal and truncation boundaries.
