# Corpus outcome reporting and repair investigation

Original run: `20261203T213245Z`, full mode, Java 21, 13 baseline-test projects.
Worktree: `/Users/matt/.codex/worktrees/corpus-outcomes-repairs/refinery-ai`.

## Product corrections

Corpus runs now use an explicit atomic JSON handoff from the modernization CLI.
The summary retains the complete typed result, including status, message,
objectives, limitations, findings, cycles and follow-up plans. Terminal output
distinguishes `needs_review` from failed processes and prints the reason.
Unfinished work still produces a nonzero corpus exit status. Missing, stale or
invalid results cannot disguise a timeout or process failure.

Security planning now respects explicit dependency overrides, including MySQL's
legacy and relocated coordinates. A framework upgrade is not sufficient evidence
that an override was updated. Security completion uses fresh, package-scoped
evidence. Optional security objectives with no independent transformation can
enter follow-up planning after their target and prerequisites are verified;
unresolved findings remain visible and still require review.

New follow-up plans treat opportunistic source cleanup, including text blocks,
as optional unless another selected repair depends on it. Previously persisted
plans and signed receipts remain unchanged; these fixes do not rewrite history.

The old run's 13 detailed child results were recovered into
`.refinery/recovered-corpus-summary.json`. All had modernization status
`needs_review`; that includes the three underlying migration failures. This is
a separate diagnostic artifact, not a rerun or a change to the original summary.

An offline replay of the saved MySQL and SnakeYAML objectives changes their
pending states to deferred while retaining every vulnerability ID. It uses
current POM declarations and retained scan data with simulated freshness, so it
demonstrates reconciliation behavior, not actual remediation or a fresh scan.
The recorded SnakeYAML case still needs complete fresh Sonar evidence before
follow-up planning. The saved Kid-bank supplement becomes optional when selected
into a new follow-up; resuming its immutable original plan preserves its old
required policy. Details: `.refinery/corpus-objective-replay.json`.

## Pi experiment

Each retry cloned the original repository at the exact pre-failure checkpoint,
replayed only the failed recipe, and used Refinery's existing pi repair backend.
Provider/model: OpenRouter `moonshotai/kimi-k2.6`, explicitly approved by the user.
The original internal agent had exhausted three repair attempts on each case.
These experiments are not full Java 21 corpus reruns.

| Project | Pi result | Verification and scope |
| --- | --- | --- |
| spring-boot-blog-rest-api | First repair attempt accepted | `mvn clean test`: 1 test, 0 failures/errors/skips, JDK 11; Boot 2.7.18 prerequisite step |
| zfile | First repair attempt accepted | `mvn clean test`: build passes, no test sources; JDK 11, Hutool 5.8.29 |
| xxl-job | First repair attempt accepted | Full reactor builds on JDK 21 with Boot 3.5.16; existing Maven configuration skips tests |

Blog REST API's patch changes `findByTags` to `findByTagsIn` and its caller,
updates the context test to JUnit Jupiter, adds the validation starter and removes
an obsolete Lombok pin. The context test actually executes successfully, but
logs an unavailable database hostname; this does not verify database operations.

Zfile's patch adapts removed/renamed Hutool APIs and casts newly long cache
counters to int. The casts retain the public method signatures but can overflow
above 2,147,483,647 hits/misses. This retains the old library's int-counter limit;
the successful build provides no runtime-test coverage for this behavior.

XXL-Job's recipe had changed imports to Jakarta while leaving framework and
annotation versions behind. Pi updated the root version properties for Boot,
Spring, MyBatis, Jakarta annotations and Groovy, and migrated a remaining mail
import. The accepted patch reaches Boot 3.5.16. Maven skips test compilation and
execution under the pre-existing `<maven.test.skip>true</maven.test.skip>`
configuration, so this is compilation evidence. No tests or assertions were
removed or disabled by the accepted patches.

All three candidates remain experiments in their isolated clones. No full
modernization rerun or independent application runtime validation was performed.

Provenance, complete results, verified commits and per-project summaries are in
`.refinery/pi-retries/PROJECT/`. The harness is
`.refinery/pi-retries/retry_failed_migration.py`. Original repositories and run
artifacts were not modified.

## Verification

Final complete Python suite: **1,064 passed, 1 skipped** in 162.85 seconds.
Command: `OPENAI_API_KEY=test-only-placeholder .venv/bin/python -m pytest -q --no-cov -p no:cacheprovider`.
The placeholder is only for offline tests that instantiate mocked AI clients.

`ruff check src tests` passes; `mypy src` reports no issues in 155 source files;
all nine changed Python files pass formatting checks; `git diff --check` passes.
Independent code review found no outstanding actionable findings. Separate
read-only review of the pi patches found no removed tests, assertions or checks;
the verification limits above remain applicable.
