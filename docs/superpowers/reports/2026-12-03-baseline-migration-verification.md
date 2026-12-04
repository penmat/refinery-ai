# Java 21 baseline migration verification

## Acceptance and provenance

The requested target is verified Java 21 / Spring Boot 3 migrations, with
remaining security and cleanup findings reported separately. A `needs_review`
full-mode result is not relabelled `completed`. A successful Maven build with no
tests is not a passing test suite.

After a reproduced runtime failure in Shop, the user explicitly selected
"Track Shop separately for now." Acceptance therefore covers the other **12
projects**. The original 13-project run remains intact, and Shop is neither
counted as verified nor silently removed from its results.

Implementation is on `codex/swagger-corpus-success`, based on `eba6ce8`.
`ba8b43b` adds preservation-oriented Swagger conversion and runtime verifiers;
`4a2d30b` adds the runtime compatibility fixes discovered during evaluation;
`f347651` fixes documentation planning across verified prerequisites. The final
Zfile compatibility changes and this report accompany those commits.

The full 13-project run lives at
`.refinery/corpus-runs/swagger-baseline-pi`. It uses a frozen earlier source
snapshot, full mode, Java 21, three jobs, and Pi with the user-approved
OpenRouter `moonshotai/kimi-k2.6` model. Its exact source hash is in
`code-provenance.json`. It was not hot-patched while running. Targeted production
replays below use newer frozen source and retain their own plans, build results,
source revisions and runtime evidence. They are not represented as a second
complete full-mode corpus run.

**Result: 12/12 projects in the agreed scope have verified Java 21 / Boot 3
migration targets**, using the original full run and the corrective production
replays below. This is not a claim that a fresh single corpus invocation on the
final Refinery revision has completed 12/12. The frozen original run reported
0 `completed`, 11 `needs_review` and 2 `failed`: Newbee API's stale snapshot was
fixed and its full run repeated; Shop was stopped after the user deferred it.
The original result files are preserved without relabelling.

The pinned follow-up input is
[`refinery-java21-baseline.yaml`](../../../evals/corpora/refinery-java21-baseline.yaml).
It retains the 12 original source revisions and leaves the original 13-project
manifest unchanged. Full-mode security/cleanup findings and unavailable analyzer
evidence can still produce `needs_review` and a nonzero exit status.

## Verified corrective replays

Paths below are relative to `.refinery/real-project-runs` in the preserved feature
worktree. These local evidence directories are ignored by Git.

| Project | Verified target revision | Original tests | Additional verification | Evidence directory |
| --- | --- | ---: | --- | --- |
| spring-thymeleaf-shop | `51c77f9d639e7584ec2ef7eb14e6f8c0bf5db866` | 4 | 9 access/login/template cases; 13 total | `thymeleaf-final` |
| kid-bank | `3a64d24862478fd7e8daf14645de2e74e14ff721` | 121 | 14 integration tests; local OAuth callback/principal/roles/CSRF/logout; original Flyway schema and identifier allocation | `kid-bank-final` |
| spring-petclinic-rest | `5c1f4064b040ef380934b9799be3b324de37b9c5` | 171 | 7 DTO and persistence cases; 178 total | `petclinic-final-20261204T034210Z` |
| flight-booking | `7b3f301bf39748bc758568953232db0eb5f197b6` | 6 | 5 actual MVC documentation checks; all 8 original operations | `flight-target` |
| spring-boot-crud-rest | `3cab18c8edd621aaf7109711edba57b70d236c58` | 9 | Original assertions retained; published full-run target | `../corpus-runs/swagger-baseline-pi` |
| spring-boot-blog-app | `fcde35aee6a3b0630efc6fc2a22ab9ba50a9a5d0` | 1 | Exact destination-BOM Thymeleaf security dialect | `spring-boot-blog-app-companions` |
| spring-boot-blog-rest-api | `afdc0c636ddc845776754573fd286684948d67b9` | 1 | Separate production-wrapper JWT issuance, tampering and expiry checks: 3 passed | `spring-boot-blog-rest-api-companions`, `jjwt-final` |
| my-blog-zhenfeng13 | `196881b6a4bb644d8a9abe59f460f63fe52a839b` | 1 | MyBatis 3.0.5 companion and original context test | `my-blog-zhenfeng13-companions` |
| xxl-job | `c3b3b22c730c2f02ce31f127d18295b4d17a4ff2` | 3 explicitly enabled; 18 unexecuted | 2 Jackson assertions and 1 print-only sample test on the final full-run target; original default skips tests | `xxl-full-target-tests` |
| newbee-mall | `167fe56fd2246b4d2ebb72bdd78f6da3d70d287e` | 0; none exist | 3 actual startup/template/anonymous redirect checks | `newbee-mall-companions` |
| newbee-mall-api | `9da74792795dc64976612fe078ed336eb65a9d7c` | 0; none exist | 5 documentation and 2 actual application startup checks on the normal full-mode target | `newbee-full-final` |
| zfile | `51c2f62cb2b6ae6ba79caac760a082ae0f53ea25` | 0; none exist | 25 runtime observations across two starts, authenticated WebDAV listing and 3 method-policy rejection controls | `zfile-full-companions-final`, `zfile-runtime-audit/full-packaged-51c2f62` |

All listed targets are Java 21 / Boot 3.5.16. The table accounts for 317 executed
original default/selected tests, plus Kid Bank's 14 additional original
integration tests. Zero-test projects remain explicit. XXL Job's selected test
run explicitly overrode the original `maven.test.skip=true` and required fresh named Surefire
reports. The remaining 18 database, application-context or live HTTP methods
were not executed; the print-only test does not establish business behavior.

The explicit corrective replay steps used the production migration runner
and no model calls. Newbee's final selected target instead comes from a fresh
normal full-mode CLI run, including its configured destination planner and
verified prerequisite publications. Earlier steps or the full
run may have used Pi; the replay claim is not a claim that all original
migrations were deterministic.

## Documentation preservation

Flight Booking's actual controllers produce all 8 original operations. Five
runtime tests verify metadata, routes and parameter behavior; its original six
tests also pass. Evidence: `flight-target/documentation-evidence-2/report.json`.

Newbee API's combined Boot, documentation and MyBatis migration ran in one
production step, one attempt, with zero repairs. Its five MVC checks verify all
62 original operations across 15 controllers, metadata, optional token headers,
ignored model arguments and request-body descriptions. Two application startup
checks exercise real services and all 13 mappers without service mocks. All 120
Java files remain present and all 16 resources are byte-identical. Evidence:
`newbee-atomic-final/verification-summary.json`.

Newbee Mall's dependency-only replay passes three actual startup/template checks:
all nine mappers and eight services register without mocks, the three public
login/registration pages render, and four protected routes retain their
anonymous redirects. There are no database connection attempts; all 88 Java
files and 410 resources remain byte-identical. Evidence:
`newbee-mall-companions/verification-summary.json`.

The MVC verifier isolates documentation using service mocks. The Newbee startup
verifier uses a datasource that refuses connections; it proves registration and
startup, not live database or business correctness. Kid Bank's OAuth probe uses
a local fake provider and an ephemeral H2 database, not Google, PostgreSQL or
SMS infrastructure.

## Defects fixed after apparently successful builds

- Preserve Spring Thymeleaf Shop's original public-route fallback and user-details registration;
  restore the Spring Security 6 Thymeleaf dialect from the destination Boot BOM.
- Replace observed MyBatis 2 / early 3.0 companions with a verified Boot 3.5
  compatible 3.0 version. Unknown ownership and conflicting declarations reject.
- Convert Kid Bank's observed legacy Google user-info SSO while retaining its
  actual principal and authority extraction, endpoints, scopes and callback
  behavior. Preserve its original shared Hibernate sequence and Flyway schema.
  Remove its exact unused legacy Azure BOM only after checking all managed
  consumers.
- Stop inferring Petclinic required fields from `minLength`. Restore only the
  original required, read-only identifier's validation and preserve optional
  fields. Detach only a deleted PetType rather than clearing the entire
  persistence context.
- Restore `javax.xml.bind:jaxb-api:2.3.1` alongside Jakarta for the observed
  legacy JJWT 0.9.1 implementation; token creation otherwise fails at runtime.
  This does not resolve the legacy JWT dependency's security findings.

The new optional saved-plan fields preserve old plan behavior when absent.
Source conversions validate ownership before OpenRewrite and apply only after
a successful rewrite; unsupported shapes remain explicit errors.

## Documentation planning across prerequisites

A fresh full-mode Newbee run reproduced a stale-snapshot error: Java 21 changed
a controller after its documentation edits were planned. `f347651` keeps the
root plan immutable and derives fresh child snapshots only through verified
publication and receipt chains at a clean, exact revision. Metadata/configuration
changes and foreign source drift still reject. Historical plans remain strict.
The new normal full-mode run passed this transition and published `abe5f2a`;
all seven real runtime checks passed on that checkpoint. The full run then
finished after six cycles with required targets verified and optional findings
deferred (`needs_review`, exit 1). The same seven checks passed again on its
final revision after the Jackson, Log4j and Tomcat updates; evidence is in
`newbee-full-final/documentation-final` and `startup-final`. The frozen source
was verified byte-for-byte against `f347651` (`code-equivalence.json`). Its explicit one-step
composition proof remains separately recorded at `newbee-atomic-final`.

## Zfile runtime and existing data

Zfile compiled before these fixes but failed at startup with H2 reserved words
and a circular field dependency. The source migration preserves the original
schema and configuration, adds only the recognized H2 keyword options, and
lazily initializes the observed dependency edge. A bounded SaToken Boot 3
starter conversion preserves the observed WebDAV methods without relaxing the
method policy outside its route. Both original cast syntax and the equivalent
Java 17 pattern-binding form have exact source guards.

The final corrective production replay starts at the original full-run target
`1694ffae`, publishes `51c2f62c`, and passes `mvn clean test` on Java 21 in one
attempt with zero AI repairs. It retains all 122 Java files and 39 resources,
changing only the POM and three intended source/configuration files. The exact
packaged probe passes 25 original runtime observations, matching file/folder
OPTIONS inventories and three method-policy rejection controls. It verifies
fresh installation, login/logout, protected admin access, local file bytes,
configuration persistence across restart and an authenticated WebDAV `207`
listing. Cloud storage and WebDAV writes are outside this evidence.

**Existing H2 1.x database files require a separate offline export/import.**
Refinery does not open or mutate them. The
[upgrade procedure](../../migrations/zfile-h2-upgrade.md) was verified on a copy
of an original installed database: 18 rows across five tables and sequence
allocation were retained, and the original/backup hashes stayed unchanged.
The imported database also passed the 25 runtime observations on production
revision `813ff1dc`, the separately preserved recommended-mode target. That
imported-data proof is distinct from the final full-mode fresh-database proof.

## Refinery verification

On the final source tree including the full-mode Milton pattern-binding case:
**1,377 Python tests passed, one skipped** in 205.37 seconds. Ruff passed across
`src`, `tests` and `evals`; all ten changed Python files passed formatting;
mypy checked 169 source files successfully. Independent review cleared the
H2 ownership and WebDAV policy changes, including the final exact source
variant. The 12-row report and pinned source manifest were cross-checked.


At `4a2d30b`: 1,293 Python tests passed, one skipped; Ruff passed and mypy checked
166 source files successfully. Runtime regression fixtures captured failures
before the fixes, then passed on production replay candidates. Independent
reviews covered source preservation, ownership and saved-plan behavior; runtime
and corpus acceptance were verified separately as described above.

At `f347651`: 1,314 Python tests passed, one skipped; Ruff passed and mypy
checked 167 source files successfully. Twenty-one focused revalidation cases
cover the verified prerequisite path and rejected proof/metadata tampering.

## Local integration

The implementation commits through `3bb9229` were fast-forwarded into local
`main` in `/Users/matt/repos/refinery-ai`. The full suite then passed again
from that checkout: **1,377 passed, one skipped** in 194.43 seconds. The only
subsequent changes record completion in this report and the plan. The checkout
loads all 12 entries in the pinned corpus as baseline-test projects. Nothing
was pushed remotely. Existing untracked user files are untouched.

The managed feature worktree at
`/Users/matt/.codex/worktrees/swagger-corpus-success/refinery-ai` and its ignored
corpus/runtime artifacts remain available for inspection and reproduction.

## Shop follow-up: excluded by user decision

The earlier target `4463838b9e1cc9ac8ff4175a649818a93637afb5` compiles on
Java 21 / Boot 3.5.16 but its unmodified Eureka main exits with
`NoSuchMethodError: SpringApplicationBuilder(Object[])`. This was reproduced
twice on an isolated clone with a Maven-resolved runtime classpath; tracked
sources remained unchanged. Spring Cloud Context 1.3.0.RELEASE and the
Edgware-era stack are incompatible with this Boot target. The broader follow-up
must preserve Zuul routing/authentication, Feign/discovery, tracing and ByteTCC
transaction behavior. A green reactor build alone is insufficient. Evidence:
`shop-runtime-audit/result.json` and both `eureka-runtime*.log` files.
