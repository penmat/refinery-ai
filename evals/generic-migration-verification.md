# Independent verification for the generic fallback evaluation

This is the evaluator configuration for the pinned twelve-project corpus. It is
**not a new migration result or proof of 100% corpus success**. Current-source
corpus verification remains incomplete, and further migration/runtime runs were
stopped at the user's request. The harness has controlled Python tests; historical
successes and upstream oracle checks are not passes for the new implementation.
The excluded `Shop` project is distinct from `spring-thymeleaf-shop`, which remains
one of the twelve pinned projects.

`prepare_baseline_verification.py` creates a new external bundle containing the
harness, existing runtime probes, original tests, expected testcase identities,
source provenance, twelve verification manifests, and a corpus file referencing
those manifests. Each manifest pins every frozen input with SHA256. The normal
migration contract supplies `{repository}` and a fresh `{artifacts}` directory;
production code contains no corpus selection.

## Oracle and source boundaries

- Original tests come from `git show <pinned upstream revision>:<test path>`, never
  the repaired candidate or historical agent-edited assertions. Their only
  adaptations are Jakarta validation/persistence/servlet namespaces, the moved
  `LocalServerPort` import, and the SpringRunner-to-Jupiter annotation/import
  transition. Original and adapted hashes are retained in `provenance/*.json`.
  The executable Mockito agent is copied into `dependencies/` and pinned like
  every other runtime input, rather than loaded from a mutable Maven cache.
- The disposable copy must still contain every original test input. Frozen test
  sources replace those inputs only in the disposable copy, preserving their
  independent assertions. Added evaluator tests must not overwrite candidate
  files. Maven receives explicit skip flags set to false.
- Expected testcase class/name pairs come from preserved original-suite reports
  and retained regression suites. Exact multiset matching rejects omissions,
  duplicate/replacement tests, failures, errors, skipped methods, and zero tests.
  Expected counts are checked while generating the bundle. Combined regression
  suites must equal the original multiset plus independently named fixture tests;
  preserving only the total count cannot substitute another test. Absent original suites
  are recorded as absent, not successful.
- Candidate application/POM/resource bytes, including dirty, untracked and ignored
  source files, are copied directly. Git/build/cache directories are excluded and
  source symlinks are rejected. Candidate and snapshot source hashes are checked
  after every command, including injected test bytes. Build outputs cannot supply
  stale Surefire evidence because `target` directories are excluded.
- The old Zfile probe clones a revision. The harness first creates a new disposable
  Git repository from the exact current filesystem and commits that snapshot; it
  never commits or checks out the candidate. The probe clones that snapshot.
  A frozen adapter changes only its three process-ownership statements: the JVM
  inherits the harness process group and is terminated/killed by child PID. Both
  original and adapter hashes are recorded. CLI cancellation/timeout terminates
  the entire owned group, including grandchildren, before outer lease release.
- Python optimization is rejected because the OAuth/Zfile probes use assertions.
  Ordinary candidate source checks are not a sandbox against a deliberately
  malicious build that fabricates reports; root contract input-integrity checks
  and process isolation remain part of the execution boundary.

## Reviewable coverage table

Historical paths below are relative to
`/Users/matt/.codex/worktrees/swagger-corpus-success/refinery-ai/.refinery/`.
Counts describe required future execution, not fresh results. `original-tests`
checks produce exact Surefire evidence; all checks retain command logs, copied
repositories, source hashes and `report.json` in their new artifacts directory.

| Project | Checks / required counts | Independently retained evidence | Capability bindings and limits |
| --- | --- | --- | --- |
| spring-thymeleaf-shop | 4 original (3 empty stubs) + 9 security/login/template tests | `real-project-runs/thymeleaf-final/runtime-evidence/`; `tests/fixtures/security/` | `h2-schema`: real context/H2 startup. Security fixture checks public pages, role denials, real password login, and role-dependent template links; not comprehensive security certification. |
| kid-bank | 121 original tests and three OAuth login roles in one combined check | `real-project-runs/kid-bank-final/`; `tests/fixtures/oauth2/runtime/` | `oauth2-policy`, `hibernate-identifiers`, `h2-schema`: callback, scopes, provider requests, principal/role checks, CSRF, logout, two saved/reloaded generated profile IDs, project schema migrations. Synthetic local provider and in-memory DB; no real Google/Twilio integration. |
| spring-petclinic-rest | 171 original + 7 DTO/deletion preservation tests | `real-project-runs/petclinic-final-20261204T034210Z/verification-repository/`; `tests/fixtures/petclinic/` | `hibernate-identifiers`: shared BaseEntity IDENTITY insertions/generated IDs and relookup in both JPA/HSQLDB and Spring Data JPA/HSQLDB profiles; 16 named original cases are mandatory. Additional checks preserve required/readOnly DTO validation. No arbitrary Swagger policy, other database dialect or custom-generator claim. |
| flight-booking | 6 original + 1 identifier oracle (combined7), and 5 isolated MVC documentation tests | `corpus-runs/swagger-baseline-pi/repositories/flight-booking/target/surefire-reports/`; `tests/fixtures/documentation/runtime-real/baselines/flight.json` | `h2-schema` via original application tests; `hibernate-identifiers` via independently verified FL/PS/FB prefix/uniqueness and cross-transaction relationship reload; `api-documentation` via pinned metadata/controllers/routes/schema tests. No concurrent-generator claim; documentation probe mocks business collaborators. Target JUnit5 fixture has not been run against a new migration candidate. |
| spring-boot-blog-app | 1 original context-load + 3 independently derived schema/seed/identifier tests | `tests/fixtures/blog-runtime/` and its pinned-upstream provenance | `h2-schema`: exact seed IDs/relationships, table columns/keys, and fresh persisted user/post/comment identifiers. Java 8 upstream passes3/3; deleted-seed and disabled-SQL controls fail. Historical Java21 candidate fails3/3; this is a known baseline regression, not a fresh migration result. Authority has a fourth explicit sequence that the three-entity insertion test does not exercise; `hibernate-identifiers` remains unbound. No full business-flow claim. |
| spring-boot-blog-rest-api | 1 original context-load + 3 JWT assertions | `real-project-runs/spring-boot-blog-rest-api-companions/`; `tests/fixtures/jjwt/` | Token issuance, invalid signatures and expiry use actual token provider. No independent API-documentation or database/business-flow oracle. |
| spring-boot-crud-rest | 9 original tests | `corpus-runs/swagger-baseline-pi/repositories/spring-boot-crud-rest/target/surefire-reports/` | `h2-schema`: original controller and live HTTP integration tests. No blanket custom-identifier-policy claim. |
| my-blog-zhenfeng13 | 1 original context-load test | `real-project-runs/my-blog-zhenfeng13-companions/` | Startup only; no independent API-documentation, SQL correctness or business-flow oracle. |
| newbee-mall | Original suite absent; 3 retained startup/template/redirect tests | `real-project-runs/newbee-mall-companions/green-startup/`; `tests/fixtures/mybatis/` | `dependency-cycle`: actual context, 9 mappers/98 statements/8 services/15 controllers. Never-connect datasource; real SQL and authenticated flows remain unverified. |
| newbee-mall-api | Original suite absent; 5 documentation + 2 actual-context startup tests | `tests/fixtures/documentation/runtime-real/` and `baselines/newbee.json`; `real-project-runs/newbee-full-final/` | `api-documentation`, `dependency-cycle`: actual startup binds 13 mappers and original routes with zero DB connections/service mocks. No SQL or authenticated business-flow claim. |
| xxl-job | 3 explicitly enabled service-free original methods | `real-project-runs/xxl-final/selected-tests.json` | 18 other original methods require external contexts/services and remain unverified. Exact three-method inventory guards the selective Maven invocation. No runtime-library capability bound. |
| zfile | Original suite absent; 25 runtime observations, original folder/file DAV method inventory, 3 route-policy controls | `real-project-runs/zfile-runtime-audit/baseline-checked/result.json`, `baseline-dav-methods/webdav-policy.json`; `tests/fixtures/zfile-runtime/` | `h2-schema`, `dependency-cycle`, `webdav-policy`: installation/login/logout, seed state, local-file download, restart persistence, authorized DAV read, method restrictions. Existing H2 1.x files, cloud drives and anonymous/wrong-credential DAV access are outside this oracle. |

A capability is bound only for the project-specific behavior above. An unmatched
required gap remains unverified; no placeholder successful check is generated.
In particular, broad documentation gaps outside Flight/Newbee and uncertain
Hibernate identifier policies outside the Kid Bank profile probe and Petclinic
shared IDENTITY contract and Flight custom-prefix contract need a suitable independent oracle. Tests cannot silently turn those gaps green.


## Identifier coverage audit

At pinned Petclinic revision `517a399cabe4dd7a40c07a81facd599df3cbf9cd`,
`model/BaseEntity.java` declares the only generated identifier mapping:
`@GeneratedValue(strategy = GenerationType.IDENTITY)`. The original
`AbstractClinicServiceTests` exercises real service persistence. In both
`ClinicServiceJpaTests` (`jpa`, `hsqldb`) and `ClinicServiceSpringDataJpaTests`
(`spring-data-jpa`, `hsqldb`), the frozen expectation inventory must contain:

- `shouldInsertOwner`
- `shouldInsertPetIntoDatabaseAndGenerateId`
- `shouldAddNewVisitForPet`
- `shouldInsertVisit`
- `shouldInsertVet`
- `shouldInsertPetType`
- `shouldInsertSpecialty`
- `shouldDeleteSpecialty`

These cover non-null/nonzero generated IDs and persisted collection growth for
Owner, Pet, Visit, Vet, PetType and Specialty. `shouldDeleteSpecialty` explicitly
saves a new entity, retrieves its generated ID, finds that entity by the ID, then
deletes it. The tests run transactionally against real HSQLDB, not mocked
repositories. They do not establish another database dialect, a numeric sequence
allocation policy, or every entity-specific association. The bundle records the
pinned BaseEntity hash and all 16 required identities in
`provenance/petclinic-identifiers.json`; missing one prevents this binding.
The seven supplemental DTO/deletion tests are retained for their separate scope.

At pinned Flight revision `70b0d9fee1e78a5df7bdebe388430756cfa1956f`, the
independent `FlightIdentifierPreservationTest` checks actual FL/PS/FB prefixes,
max-plus-one uniqueness, and relationships reloaded across transactions. Existing
provenance records the upstream Java8 oracle1/1 and combined original6+oracle7/7
passes, plus wrong-prefix and duplicate-FB27 negative controls that fail. The
frozen JUnit5 counterpart changes only four runner/import statements; assertion
bodies are identical. The builder adds its exact named testcase to the original
six and binds `hibernate-identifiers` only when that identity is present. No
new-source candidate execution or concurrency guarantee is claimed. Evidence is
in `tests/fixtures/flight-identifiers/provenance.json`.

At pinned blog revision `28b0f6b477a37fa329e18c3591e62f0deb9ac4f0`,
Authority, BlogUser, Post and Comment each declare a separate named sequence with
initial value10 and allocation size1. The existing oracle verifies ID10 for newly
persisted BlogUser/Post/Comment and reads their relationships through JDBC. Its
Authority assertions inspect only the seeded rows. That leaves `authority_seq`
unexercised, so the current manifest does not claim `hibernate-identifiers` for
this project. Its independent `h2-schema` oracle remains required.

## Preparation and execution

From this feature workspace, prepare a **new** external bundle after source freeze:

```sh
.venv/bin/python evals/prepare_baseline_verification.py \
  --output /tmp/refinery-generic-verification-frozen \
  --historical-workspace /Users/matt/.codex/worktrees/swagger-corpus-success/refinery-ai \
  --jdk /Users/matt/.sdkman/candidates/java/21-tem \
  --maven /Users/matt/.sdkman/candidates/maven/current/bin/mvn \
  --mockito-agent /Users/matt/.m2/repository/org/mockito/mockito-core/5.17.0/mockito-core-5.17.0.jar
```

Preparation is read-only with respect to both workspaces, invokes no model/Maven/
Java processes, and fails on missing/ambiguous inventories. The JDK basename
`21-tem` is required by the frozen Zfile probe's supplemental policy controls.
Zfile also requires macOS `sandbox-exec` and offline cached Maven dependencies.
Maven checks run offline; unavailable dependencies/infrastructure fail visibly.
The blog application unconditionally starts its H2 TCP server; its check sets
`-Dh2.bindAddress=127.0.0.1` and requires permission to bind loopback port9092.

After the production source is cleared for execution, run the affected projects first:

```sh
.venv/bin/refinery run-corpus /tmp/refinery-generic-verification-frozen/corpus.json \
  --mode full --target-java 21 --repair-backend pi --jobs 1 \
  --project zfile --project kid-bank --project spring-petclinic-rest \
  --project flight-booking --project newbee-mall-api --project spring-boot-blog-app \
  --output-directory .refinery/generic-fallback-runs/affected-first
```

Then run all twelve pinned projects with fresh clones and evidence:

```sh
.venv/bin/refinery run-corpus /tmp/refinery-generic-verification-frozen/corpus.json \
  --mode full --target-java 21 --repair-backend pi --jobs 1 \
  --output-directory .refinery/generic-fallback-runs/twelve-projects
```

These commands retain the configured Pi provider/model and normal repair budgets.
Do not reuse a destination containing a prior run. Inspect the corpus summary and
each check report separately; `needs_review` is not a passing runtime check.

Alternatively supply one
`manifests/<project>.json` explicitly through `--verification-manifest` on a normal
modernization run. Standalone execution of one frozen check is also available:

```sh
JAVA_HOME=/Users/matt/.sdkman/candidates/java/21-tem \
PATH=/Users/matt/.sdkman/candidates/java/21-tem/bin:$PATH \
.venv/bin/python /tmp/refinery-generic-verification-frozen/evals/verify_baseline_runtime.py \
  --definition /tmp/refinery-generic-verification-frozen/definitions/flight-booking/original-tests.json \
  --repository /absolute/path/to/current/candidate \
  --output /tmp/new-flight-verification-evidence
```

Standalone execution must retain the bundle unchanged. The normal migration
contract additionally checks all pinned external input hashes before/after checks.
Each check may run multiple Maven/runtime commands; the contract timeout is one
hour and each subprocess has its own timeout. The core contract governs model
budgets, publication, opt-out and retries.

Controlled harness tests:

```sh
.venv/bin/python -m pytest tests/test_baseline_runtime_harness.py -q --no-cov
.venv/bin/ruff check evals/verify_baseline_runtime.py evals/prepare_baseline_verification.py tests/test_baseline_runtime_harness.py
```
