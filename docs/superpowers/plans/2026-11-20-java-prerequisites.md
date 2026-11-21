# Java migration prerequisites and locked recipes

User approved fixing prerequisite ordering and resolving floating recipe versions once during planning.

## Design

Full mode uses the composite Java migration recipe, including its nested Java 17 work, with dependency/plugin selectors resolved to exact versions. Save generated recipe definitions and version provenance inside the immutable destination and child plan. Preserve conditions and artifact pins. Retries execute the saved definitions without fetching a new recipe catalog or choosing new versions. Unsupported selectors fail planning explicitly.

Before raising Java bytecode, prepare a sourced Spring Boot bridge that supports the existing source level and the requested target. Keep intermediate prerequisites receipt-based, so a later final framework version does not make completed bridge work pending again. Minimal keeps its build-only Java recipe. Existing saved plans retain their serialization/digests and require regeneration to gain new prerequisite behavior.

## Tasks

1. TDD recipe locking, selector matching, provenance, nested conditions and wildcard project coordinates; independent delegated implementation in recipes/locking.py and catalog/source support.
2. TDD saving locks through destination, batching, receipts, validation and actual OpenRewrite config generation. Include lock contents in identity and prevent batch substitution.
3. TDD framework/tooling prerequisites and gating Java/final framework changes. Explicitly pin compatibility preparation; choose no speculative Java 17 checkpoint when a documented framework bridge supports Java 21 directly.
4. Replay the failing Petclinic sequence in an isolated copy; test prerequisites and the frozen Java21 recipe with real Maven builds. Preserve the user's repository and running processes.
5. Run full backend tests, lint/type checks and fresh review; merge verified changes into local main according to the established workflow.

Review focus: legacy saved-plan digests, floating version leakage, precondition loss, bridge reactivation, stale receipt reuse, framework/Java ordering and unverified no-op steps.

## Validation and remaining work

The isolated Petclinic replay from source Java 8 / Spring Boot 2.6.2 passed `clean test` after each of the locked tooling preparation, Spring Boot 2.7.18 bridge, and frozen full Java 21 recipe. The full recipe includes Java 17 transformations internally. No separate Java 17 build checkpoint is needed for this verified bridge.

A follow-on replay of the existing bounded Spring Boot 3.5.16 wrapper applied successfully but failed compilation: removed WebSecurityConfigurerAdapter and generated javax APIs. Several existing deterministic security repairs are gated to native OpenRewrite recipe names and exclude the full-mode wrapper. This remains a separate framework migration issue; this change does not claim an end-to-end successful full-mode migration. Reproduction logs are at /private/tmp/refinery-java-prereq-repro-v2/. The original Petclinic checkout was not changed.

Locking supports stable numeric wildcard selectors and latest.release, preserving supported literal version suffixes and recipe preconditions. Unsupported selectors fail planning explicitly. A new plan is required to use this behavior; old saved plans keep their original definitions and digests.

Fresh review found no remaining blockers after adding per-module bridge verification and rejecting malformed raw recipe lists.
