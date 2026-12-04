# Corpus outcomes and recovery

The user approved three fixes after inspecting corpus run `20261203T213245Z`:
preserve detailed outcomes, resolve stalled security objectives and unexpectedly
mandatory source cleanup, and retry three failed migrations using pi.

## Approach

Preserve the typed modernization result through a dedicated result artifact from
the child CLI to the corpus runner. Report `needs_review` separately from process
failure, including the message, plan ID, cycles, objectives, limitations and
findings. Keep nonzero overall exit when review or failure remains. Parsing mixed
human logs is fragile; treating every review outcome as success loses information.
Existing profile execution and old summaries must remain readable.

Correct security planning/reconciliation at its existing boundaries. A framework
upgrade must not silently claim it replaces an explicitly pinned dependency.
Where an optional security objective has no executable work left after its
prerequisite succeeds, retain the unresolved finding and permit follow-up repair
planning rather than leaving the run permanently pending. Never label a remaining
vulnerability fixed without fresh package-scoped evidence. Source cleanup selected
as opportunistic follow-up is optional; genuine compatibility prerequisites stay
required. Do not rewrite signed/immutable saved plans in place.

Retry `spring-boot-blog-rest-api`, `xxl-job`, and `zfile` with the installed pi
adapter, inheriting pi's configured provider/model. Use separate experiment clones
and the failed migration's saved plan/checkpoint. Keep original artifacts intact.
Run real build/tests and report both successful and unsuccessful attempts. A
successful failed-step retry is not evidence that the entire full run is complete.

## Constraints

Code changes stay in the new managed worktree. Use TDD and replay saved evidence
where possible. No whole-corpus rerun, no direct manual fixes to the Java projects,
no credential disclosure, and no modifications to unrelated running processes.
