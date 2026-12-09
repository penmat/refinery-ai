# Generic Boot migration regression recovery

Petclinic's historical Boot 3 migration passes again using generic deterministic
repairs. No production rule selects a Petclinic name, application-specific path, domain property, or
known source hash. The original sample and main Refinery checkout remain untouched.

## Why it regressed

Commit `5d60ce1` removed application-specific persistence replacements and
trailing-slash compatibility repairs when introducing verified generic fallback.
The replacement did not establish a fresh successful Petclinic result. Disabling
agent repair left those behaviors uncovered. The prior IDENTITY work removed the
identifier-verification blocker, but did not restore these removed behaviors.

## What changed

- JPA query repairs derive physical-column/property relationships from actual
  entity declarations and inherited identifiers. They update supported scalar
  predicates in typed `EntityManager.createQuery` calls; native SQL is unchanged.
- Spring MVC repairs add the diagnosed trailing-slash spelling to a unique
  declared route, preserving other method annotations and mapping conditions.
  Visible path-specific authorization, custom matchers and ambiguous ownership
  cause refusal.
- For a diagnosed plain-entity removal followed by an explicit bulk deletion of
  the same identity, the repair removes the redundant early removal and evicts
  only that identity after deletion. It does not clear the persistence context.
- The production runner's applicability check uses the same read-only edit plan,
  so these repairs are actually reached. Existing security and DTO validation
  repairs continue through the existing verification/rollback stages.

The [design](../specs/2026-12-09-generic-boot-regressions-design.md) records the
bounded subset and refusal behavior. Unsupported applications still fail visibly;
this is not a general Java compiler or proof of arbitrary persistence semantics.

## Historical input and reproducible local evidence

Upstream sample: `spring-petclinic-rest` v2.6.2, commit
`517a399cabe4dd7a40c07a81facd599df3cbf9cd` (2021-12-28). This is an old version,
not current upstream.

The replay begins at the already verified Java 21 / Boot 2.7.18 checkpoint
`5b39c815686bd2c06b6cdcc3cadc839f53b61724` and retries the same saved Boot 3.5.16
step with fresh capability discovery. It is a targeted framework-migration
regression, not a clean-start Java 8 modernization or a model-cost benchmark.

The managed worktree retains ignored evidence under
`.refinery/validation/petclinic-generic-20261209/`: `retry.py`, the original-state
snapshot, saved plans, each run's build logs/results, the disposable repository,
and a separate preservation checkout with the seven existing fixtures added.
The script uses the local saved failed-step manifest; it does not invoke a model.

To repeat this local regression, keep the original source read-only, create a
fresh local clone at the checkpoint above, point the retained driver at that
clone, and run it with `PYTHONPATH=src` and JDK 21. Then copy the fixtures from
`tests/fixtures/petclinic/` into another clone of the verified result, preserving
their Java packages, and run `./mvnw clean test`. A passing migration requires all
171 original tests; the independent preservation run requires all 178 tests with
zero failures, errors or skips. The default Python suite uses renamed synthetic
projects to exercise the generic rules; the live Maven replay is opt-in.

## Results

Implementation: `e25012f` (documentation-only completion follows).
Run: `d44fc144006940b0b61d1c2a98f05108`.
Verified candidate: `d93fbd718320d03ca4ec3cb021dc5b0160f7c6e2`.

| Check | Result |
| --- | --- |
| Source baseline, `./mvnw clean test` | 171 passed, no failures/errors/skips |
| Production migrated build | 171 passed, no failures/errors/skips |
| Separate preservation checkout | 178 passed, no failures/errors/skips |
| Generic/deterministic/AI repair tests | 174 passed |
| Full Python suite | 1,592 passed, 1 skipped; 191.78 seconds |
| Ruff and mypy | Passed; mypy checked 179 source files |
| Changed Python formatting and Git whitespace | Passed |

The final candidate's tracked tree is identical to the earlier green candidate
that passed the first preservation run. The additional final preservation run
also passed. All 171 migrated testcase identities occur in the 178-case report;
the extra seven are precisely the existing DTO and deletion fixtures. Comparing
all original `src/test` files against the verified checkpoint found only two
`javax.validation` imports changed to `jakarta.validation`; executable bodies
are unchanged.

Runtime: Temurin JDK 21+35, Maven wrapper 3.6.3, target Boot 3.5.16. The final
production replay took 91.11 seconds with existing dependency caches. Three
deterministic repair rounds ran; no model calls or model API charges. This is
not a cold-cache performance measurement.

The full suite used the offline fixture key `test-only-placeholder` and allowed
localhost binding for monitor tests. The existing skip is unchanged.

The final result was applied only to the disposable repository. The original
sample's HEAD/status/diff exactly match their pre-run snapshot. Final provenance
is in `provenance-final.json`; logs are `retry-final.log` and
`preservation-final.log`. Full run manifests, receipts and logs remain under the
copy's `.refinery/migration-runs/` directory.

## Review and scope

One independent whole-branch review identified unsafe cases in deletion control
flow/dataflow, version/callback detection, route authorization and collision
analysis, annotation ownership, receiver shadowing, and unresolved identifier
column metadata. Twelve reproductions failed before the fixes and passed after;
an additional unresolved entity-name regression is also covered. The fix pass
was verified with 174 focused repair tests. The real replay additionally exposed
an overly broad refusal for unrelated wildcard routes; collision tests now
distinguish unrelated patterns from overlapping handlers.

Parameterized routes remain outside automatic rewriting, as designed. They are
considered for collisions. Their automatic migration would require further
source and request-matching analysis; leaving them untouched may require another
repair. The reviewer did not repeat the full suite or Maven replay; the executor
ran those and retained their evidence.

## Reference semantics

Spring Framework 6 changed the default for trailing-slash matching; see the
[Spring upgrade guide](https://github.com/spring-projects/spring-framework/wiki/Upgrading-to-Spring-Framework-6.x).
Hibernate 6 removed implicit pass-through of unresolved HQL identifiers; see the
[Hibernate migration guide](https://docs.hibernate.org/orm/6.0/migration-guide/migration-guide/).
Bulk deletion does not synchronize the persistence context or cascade like entity
removal; see [Jakarta Persistence 3.1](https://jakarta.ee/specifications/persistence/3.1/jakarta-persistence-spec-3.1).
These constraints motivate the narrow repairs and the additional runtime checks.
