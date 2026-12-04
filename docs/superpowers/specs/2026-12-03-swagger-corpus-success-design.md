# Preserve Swagger behavior in baseline corpus migrations

## Intent and approved direction

The user approved extending full-mode Swagger conversion for Flight Booking and
Newbee Mall API, then verifying generated `/v3/api-docs` metadata, routes and
parameters, with the broader aim of 100% baseline-corpus migration success.
The earlier profile successes removed Flight Booking's Docket bean and Newbee's
configuration; compilation alone is insufficient acceptance.

## Approaches

Extend the existing bounded, deterministic documentation conversion and keep it
atomic with the Boot upgrade. This is the approach the user selected. Reusing
the older profile without additional preservation checks would repeat the known
configuration loss. Letting an unconstrained repair agent remove blockers before
planning would lose the existing reproducibility and validation guarantees.
Repair agents remain available for genuine build failures after a valid plan.

## Scope and behavior

* Preserve Petclinic's existing conversion and immutable saved-plan behavior.
* Support single-module Maven MVC projects with a single recognized Docket:
  SWAGGER_2 or OAS_30, all-routes or literal base-package selection, and `any()` or
  literal Ant paths. Unknown predicates, groups and security customizations must
  remain explicit unsupported cases; no configuration deletion.
* Preserve literal ApiInfo/Contact metadata and the observed ApiInfoBuilder
  title/description/version form. Preserve unrelated configuration beans,
  comments and string literals.
* Preserve Newbee's ignored argument types and optional string `token` header on
  documented operations. Do not alter application authentication or interceptors.
* Convert observed legacy Api, ApiOperation, ApiParam and ApiModelProperty
  annotations to OpenAPI annotations with
  faithful metadata. Handle explicit and wildcard imports and balanced arguments;
  reject unknown members/shapes rather than silently dropping information.
* Accept unambiguous direct Springfox starter or matching swagger2/swagger-ui
  dependency pair. Replace the old stack with an exact compatible Springdoc 2.8
  version selected by existing planning. Preserve other dependencies. Conflicting
  versions, custom ownership or mixed stacks must still block explicitly.
* Keep planned source edits deterministic and validated against source drift.
  Version new payloads and source edits as version 2; absent version means version
  1 with the original converter, including the unplanned-source scan. Historical
  payloads remain governed by their original validation semantics.

## Implementation boundaries

Builder may factor configuration and annotation conversion into small modules;
`convert_source` and `prepare_documentation_edits` remain the integration seam.
Package/path selection must affect the default `/v3/api-docs`, not just a newly
introduced grouped endpoint. Use Springdoc APIs compatible with the selected
2.8 release. Generated identifiers must avoid collisions. Scope includes the
concrete corpus constructs and negative tests for unsafe nearby shapes, not a
general Java parser or arbitrary Swagger DSL translator.

Boot/Jakarta and documentation edits can touch the same controller. Preflight
must validate original snapshots before invoking OpenRewrite. After successful
rewrite, version-2 composition may recognize only the exact javax-to-jakarta
package changes declared by the bounded Boot wrapper and import reordering or
formatting; strings and application statements must retain their meanings.
Apply documentation conversion to that verified intermediate source. All other
drift rejects the candidate. A failed combined step is never published; existing
MigrationRunner candidate isolation/rollback remains the transaction boundary.
Version-1 payloads retain the original exact-source comparison.

Pinned input corpus is run `20261203T213245Z`: Flight Booking at
`70b0d9fee1e78a5df7bdebe388430756cfa1956f`, Newbee Mall API at
`0879d5a1fac0c2a42c99eaf70d8b2f6e92aa05a4`. Flight selects
`com.dxbair.services.flightbooking` and `/**`; preserve its title, description,
version, terms, contact and license literals. Newbee selects `ltd.newbee.mall.api`,
uses OAS_30, excludes MallUser and AdminUserToken arguments, and adds optional
string header `token` described as 登录认证token. Its metadata is title
新蜂商城接口文档, description swagger接口文档, version 2.0. Annotation inventory:
Api(value/tags), ApiOperation(value/notes), ApiParam(value and shorthand),
ApiModelProperty(shorthand); additional members must be explicitly tested or
rejected. Preserve unicode and escaped strings.

## Verification

1. Regression tests reproduce both real blockers before implementation, retain
   the prior Petclinic behavior, and exercise source drift, comments/strings,
   wildcard annotations, unknown members and dependency ambiguity.
2. A reproducible Maven integration fixture starts a real Boot 3.5/Springdoc 2.8
   MVC context with converted configurations/controllers and requests actual
   `/v3/api-docs`. Assert metadata, expected and excluded paths, annotation text,
   token header presence/optionality, and absence of ignored argument objects.
   Exercise package/path filtering with deliberately out-of-scope controllers.
3. Run the two real projects from original checkpoints through the production
   migration path. Verify their actual generated docs in isolated application or
   MVC test contexts. Database/service mocks may isolate documentation generation
   but must be identified; they do not establish business/database correctness.
4. Rerun all 13 selected baseline projects in full mode targeting Java 21 with pi
   repair, using the already approved OpenRouter/Kimi destination. Record actual
   targets, build exits, executed/skipped test counts, findings and failure causes.
   Iterate on observed migration defects with focused regressions. Do not change
   outcomes or suppress findings merely to make a success percentage green.
5. Full Python suite, lint/types/changed-file formatting and independent review.

The user selected verified migrations with findings reported separately as the
100% metric. Strict full-mode completion remains separately visible in the
report. Missing/skipped tests are never presented as executed tests.

## Constraints and artifacts

Use a new managed worktree based on main eba6ce8; preserve the normal checkout,
existing runs, and active processes. Fresh clones and logs live under `.refinery`
in this worktree. Keep database/service changes confined to disposable test
contexts. No silent removal of tests, security or documentation configuration.

Primary reference: https://springdoc.org/migrating-from-springfox.html (annotation
mapping, metadata bean, package/path selection); use the existing Boot 3.5 to
Springdoc 2.8 compatibility mapping, not the page's newer starter version.
