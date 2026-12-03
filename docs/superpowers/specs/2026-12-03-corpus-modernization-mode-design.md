# Corpus modernization mode

The user wants to run the existing evaluation corpora through full modernization
targeting Java 21, using the same workflow as the latest Petclinic run.

Add `run-corpus --mode full --target-java 21`. Also accept the existing minimal
and recommended modes; a target without a mode defaults to recommended, matching
`run`. A mode requires a target. Reject mixing a target or mode with named profiles.
Keep the existing default profile and ordered profile pipelines unchanged.

## Approach

Extend the existing corpus runner to invoke `run --mode MODE --target-java N
--apply` once per cloned project. This reuses modernization planning, analysis,
verification and repair directly. A synthetic Java 21 profile would not provide
full-mode behavior; a separate corpus runner would duplicate selection, cloning,
concurrency and reporting. Reusing the runner is the implementation choice.

Keep filtering, pinned refs, jobs, timeouts, cycle limits, repair settings and
failure exit codes working in both paths. Record `mode` and `target_java` in the
corpus summary; mode runs have no profile or profile stages. Detailed modernization
artifacts remain in each clone's `.refinery` directory.

Document commands for the existing Java 8 and Java 17 corpora. Add a convenience
script for the baseline Java 8 corpus with full mode and Java 21. Do not launch a
live corpus run as part of implementation or modify any existing project checkout.
