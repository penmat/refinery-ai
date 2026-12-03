# One-time initial test coverage

## Intent and scope

Show the measured initial line and branch coverage in Refinery's Analyze UI, for example `Line coverage: 62%` and `Branch coverage: 38%`. These are illustrative values, not constants. There are no trends, comparisons, coverage targets, or generated tests.

## Approach

The user selected coverage on the existing first baseline test run. An additional test run during Analyze was considered and rejected because it duplicates work. Reading existing reports alone was also considered, but cannot establish that a report belongs to the initial run.

Instrument only the first baseline test attempt in a parent modernization/profile run, inside the existing disposable baseline worktree. Use invocation-scoped JaCoCo configuration for Maven and Gradle; do not persist coverage configuration in application build files. Unsupported commands or incompatible instrumentation produce an explicit unavailable result. Preserve normal build/test verification and do not interpret coverage collection failure as measured zero coverage.

## Lifetime and persistence

Persist the attempt before starting the instrumented command, using the existing safe state-directory conventions and parent run identity. Later JDK attempts, child migrations, repairs, final verification, and resumed execution must not request coverage again. A new top-level run gets its own initial attempt. Interrupted attempts remain explicitly unavailable rather than being retried with instrumentation.

Record the result in the migration journal and expose it through the monitor's run summaries so Analyze can show it while the child baseline is running and after reload. Keep the first result through subsequent analysis visits. Historical runs without a measurement show unavailable; runs awaiting their first baseline show not yet collected. Runs without a baseline never fabricate a result.

## Measurement and UI

Read fresh JaCoCo XML from the instrumented baseline workspace before its removal. Aggregate covered and missed counters across modules rather than averaging percentages. Avoid counting both aggregate and constituent reports. Reject malformed, stale, incomplete, or unsafe report inputs. Zero covered out of a positive total is 0%; a zero denominator is unavailable for that metric.

Display the two plain text readings in the Analyze node/details with an initial-test label. Missing metrics say `Unavailable` with a short reason, including unsupported build, missing report, failed test/coverage run, or no measurable branches. Do not add coverage to the existing score comparison UI.

## Validation

Use test-first changes for report parsing, baseline command instrumentation, durable one-attempt behavior (including failure and resume), journal/API propagation, and Analyze rendering. Verify both exact example readings, zero coverage, unavailable states, preservation through later visits, and absence of coverage flags on subsequent test commands. Run the affected Python and monitor tests, lint/type checks, and rebuild the packaged monitor assets.

## Builder decisions

Implementation may choose the internal result model, a pinned compatible JaCoCo version, temporary Gradle configuration, and small UI styling details. Existing project-provided coverage settings remain the project's own behavior; the one-time constraint applies to instrumentation added by Refinery.

## References

- [JaCoCo Maven agent preparation](https://www.jacoco.org/jacoco/trunk/doc/prepare-agent-mojo.html)
- [JaCoCo XML reporting](https://www.jacoco.org/jacoco/trunk/doc/report-mojo.html)
- [Gradle JaCoCo integration](https://docs.gradle.org/current/userguide/jacoco_plugin.html)
