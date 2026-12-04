# Swagger preservation and baseline migration success implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Independent converters use superpowers:dispatching-parallel-agents; final review is independent.

**Goal:** Preserve Swagger behavior for Flight Booking and Newbee Mall API and pursue verified migrations across the 13-project baseline corpus.
**Architecture:** Versioned deterministic documentation payload, independent configuration/annotation converters, bounded composition with the Boot rewrite, real MVC endpoint verification.
**Tech Stack:** Python/Pydantic/pytest; Maven, Java 21, Boot 3.5 and Springdoc 2.8.
**Spec:** `docs/superpowers/specs/2026-12-03-swagger-corpus-success-design.md`

## Global constraints

- Preserve metadata, route/package filters, ignored types, token header, authentication and tests.
- Unknown shapes fail explicitly; do not delete configurations or suppress findings.
- Version-1 saved plans keep original conversion/validation semantics.
- Work in this isolated worktree; original corpus artifacts and normal checkout stay intact.
- Success metric: verified target migrations/tests; remaining findings reported separately.

## Review focus

- Java string/comment lookalikes and escaped/unicode annotation values.
- Partially recognized DSL chains or annotation members must not lose semantics.
- Same-file Jakarta edits must compose; unrelated source drift must reject.
- Package/path filtering must affect the default endpoint, including negative paths.
- Empty/skipped test suites and unresolved findings must remain visible in results.

### Task 1: Legacy annotation converter

Own `src/refinery_ai/documentation_annotations.py`, `tests/test_documentation_annotations.py`.
Interface: `convert_annotations(source: str) -> str`; unchanged unrelated Java, ValueError for unsupported legacy annotation constructs. No import of documentation_support (avoid circular dependency).
- [x] RED: real Newbee annotations with explicit/wildcard imports; strings/comments, unknown members, name collisions.
- [x] Implement balanced token-aware conversion for observed Api/ApiOperation/ApiParam/ApiModelProperty; preserve semantic values.
- [x] GREEN: focused tests/lint, return integration notes.

### Task 2: Docket/configuration converter

Own `src/refinery_ai/documentation_config.py`, `tests/test_documentation_config.py`, new configuration fixture files.
Interface: `convert_configuration(source: str) -> str`; new recognized Flight/Newbee configs, preserve other beans/comments; reject unsupported DSL. No import of documentation_support.
- [x] RED: original corpus configs; assertions for metadata, package/Ant paths, ignored argument types, token header; reject unknown chains/security and collisions.
- [x] Implement faithful conversion using compatible Springdoc APIs that affect default `/v3/api-docs`.
- [x] GREEN: focused tests/lint, return runtime expectations.

### Task 3: Integrate versioning, ownership and Boot composition

Own `documentation_support.py`, `modernization/documentation.py`, `openrewrite.py` as needed; new integration tests.
Interfaces: keep existing `convert_source` API for version1, add version dispatch and version2 pipeline consuming Tasks1/2. Versioned SourceEdit and DocumentationPlan; prepare_documentation_edits receives explicit post-rewrite context for recognized Jakarta changes.
- [x] RED: historical payload behavior, new payload determinism, split Springfox2 dependencies, mixed ownership rejection, Jakarta+Swagger same source, unrelated drift rejection.
- [x] Implement version2 planning/validation and bounded post-rewrite composition; retain v1 paths.
- [x] GREEN: all documentation and migration adapter tests.

### Task 4: Real generated documentation verification

Own `evals/verify_swagger_documentation.py` and Maven fixture under `tests/fixtures/documentation/runtime`.
- [x] Create reproducible runtime test of converted real configurations with representative controllers and excluded routes; prove pre-fix failure.
- [x] Request actual `/v3/api-docs` with Boot3.5/Springdoc2.8; assert metadata, paths, annotations, optional token and ignored types.
- [x] Migrate both real projects through production path and inspect actual docs; document isolation/mocking limits.

### Task 5: Corpus verification and integration

- [x] Fresh 13-project baseline run: full mode, Java21, pi repair with approved configured provider/model.
- [x] Classify real failures and fix reproducible migration defects with focused regressions; retry affected projects.
- [x] Report targets, executed/skipped tests, findings and unresolved blockers separately; do not call needs_review completed.
- [x] Full Python suite (1,377 passed, one skipped), lint/types/format, independent review and completion report.
- [x] Commit and integrate locally into main under the existing user authorization; merged checkout passed 1,377 tests with one skipped. Preserve the host-managed evidence worktree.

### Runtime preservation defects discovered during Task 5

- [x] Reproduce Shop anonymous login/registration redirects; preserve its original security fallback and user-details service registration.
- [x] Restore the Spring Security 6 Thymeleaf dialect using the exact destination BOM version; verify actual USER/ADMIN page rendering.
- [x] Reproduce Newbee full-app startup failure with MyBatis 2; verify required MyBatis 3.0.5 compatibility against all actual mapper registrations without database connections.
- [x] Integrate bounded Kid Bank OAuth2 conversion, unused legacy BOM removal and original Flyway sequence preservation; verify the real login callback, principal, roles, logout and schema-generated identifiers.
- [x] Replace Petclinic's inferred required fields with restoration of original read-only identifier validation; keep its optional API fields optional and preserve unrelated managed entities during deletion.
- [x] Verify ownership boundaries and saved-plan compatibility for all new optional Boot conversion fields; review and run the complete suite after integration.
- [x] Reproduce stale documentation snapshots after Java 21 prerequisites; derive exact child snapshots from verified publications without mutating original plans or accepting changed metadata. Independent review and 21 focused regressions pass; full suite 1,314 passed, one skipped.
- [x] Complete fresh normal Newbee full-mode replay and Zfile runtime comparison. Shop is tracked separately by explicit user decision after its legacy Spring Cloud startup failure; the acceptance target is the remaining 12 projects.
