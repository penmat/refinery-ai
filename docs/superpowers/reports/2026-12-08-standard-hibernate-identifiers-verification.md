# Standard Hibernate identifiers: implementation and Petclinic retry

The generic IDENTITY classification is implemented. The isolated Petclinic retry
gets past the identifier-verification gate and Spring Security compilation errors,
but the migration still fails its existing tests. This is not a successful sample
migration or evidence of complete database compatibility.

## Implementation

Implementation revision: `f97b94131b0685fd3222fd5b67e0ea159c00a5d2`.

Explicit numeric JPA IDENTITY fields, getters, and mapped-superclass declarations
can use normal baseline and migrated build/test verification. Simple assigned
numeric/string IDs may coexist. Plans explain the reliance on existing tests;
they do not claim independent persistence proof or measured identifier coverage.
Saved plans and explicit checks retain their obligations.

The classifier keeps custom/unknown generation, composite IDs, subclass ID
redeclarations, alternate JVM sources, and conflicting XML/configuration on the
independent-verification path. Existing sequence support is unchanged. No rule
selects Petclinic or another corpus project by name.

The whole-branch review found five important issues: custom/composite identifiers
masked by IDENTITY, alternate mapping configuration, Groovy mappings, overly broad
name shadowing, and ordinary `java.util.*` imports. Reproductions failed before
the fixes and passed afterward. The real retry also exposed an overly strict
assigned-ID restriction; a generic assigned-string-ID regression covers it.

## Verification

| Check | Result |
| --- | --- |
| Focused identity, capability, and sequence tests | 91 passed |
| Full offline Python suite on the implementation revision | 1,543 passed, 1 skipped; 207 seconds |
| Ruff lint | Passed |
| Mypy, `src` | Passed, 177 source files |
| Ruff formatting, changed Python files | Passed |
| Repository-wide formatting | 24 pre-existing files flagged; all byte-identical to the branch base |

The full suite used `OPENAI_API_KEY=test-only-placeholder` for offline fixtures
and `PYTHONPATH=src`. Local monitor tests need permission to bind loopback ports;
the successful suite ran outside the filesystem/network sandbox. No live model
requests were made by this verification.

## Historical Petclinic input

This uses the historical `spring-petclinic-rest` v2.6.2 sample, pinned upstream at
`517a399cabe4dd7a40c07a81facd599df3cbf9cd` (2021-12-28), originally Java 8 and
Spring Boot 2.6.2. It does not test the current upstream application.

The retry starts at the original failed run's last verified checkpoint,
`5b39c815686bd2c06b6cdcc3cadc839f53b61724` (Java 21, Spring Boot 2.7.18).
It repeats only the failed Boot 3.5.16 destination step, preserving its recipe
options and documentation-conversion inputs while computing a fresh capability
contract. This is not a complete modernization replan or a clean-start benchmark.
The original plan and original checkout were not edited.

Run ID: `7eb40a9155d74cf5a34cdb90196e2ec0`.
Runtime: Eclipse Temurin JDK 21+35; Maven wrapper configured for 3.6.3.
Baseline and migrated verification command: `./mvnw clean test`.
Repair mode: deterministic only, up to four repair attempts; one repair ran.

| Observation | Result |
| --- | --- |
| Baseline | 171 tests, all passed |
| Identifier classification | `BaseEntity.java` recognized; no capability gaps |
| Generic security repair | Converted both adapter-based configurations to `SecurityFilterChain` beans |
| Compilation after repair | Passed |
| Migrated tests | 171 run: 145 passed, 22 failures, 4 errors, 0 skipped |
| Overall migration | Failed; no published revision |
| Elapsed run time | 60.53 seconds, with existing dependency caches |
| Model calls / model API cost | 0 / $0; compute costs not measured |

Four errors report Hibernate path expressions `pet_id` and `type_id` in deletion
queries, across the JPA and Spring Data JPA service tests. Twenty-two controller
assertions fail, mostly expecting 200/201/404 but receiving 400, plus a missing
validation-error header. Their root causes were not repaired in this change.

The failed migration rolled back to the starting checkpoint. The original
sample's HEAD, tracked diff, and status were checked against their pre-run values
and are unchanged. No sample PR was created because the migration did not pass.

## Local evidence

Ignored artifacts are retained under
`.refinery/validation/petclinic-identity-20261208/` in the implementation worktree:

- `repository/`: separate local clone and migration worktrees.
- `retry-unsandboxed.py`: exact targeted retry driver.
- `provenance-final.json`: source run, revision, classifier digest, options summary,
  and original-checkout preservation result.
- `run-final.log` and `result-unsandboxed.json`: final retry output and result.
- `repository/.refinery/migration-runs/7eb40a9155d74cf5a34cdb90196e2ec0/`:
  frozen plan, baseline receipt, build logs, and Surefire reports.
- `verification/`: final Python suite output, formatting findings, and review ledger.

Earlier sandbox retries are diagnostic attempts, not additional benchmark samples:
Mockito instrumentation failed under the sandbox. The reported final result above
comes from the run with JVM instrumentation available.

## Review scope decisions

Runtime database probes remain deferred as approved. Existing tests can miss
database-specific identifier behavior, so the plan explicitly states this limit.
No additional sequence strategies were introduced; unsupported sequences may still
need checks. The review deferred judging execution outcomes until the runs finished;
the results above settle those outcomes, including Petclinic's failed status.
