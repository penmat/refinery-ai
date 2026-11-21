# Swagger Compatibility Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Make the full-mode Boot 3 migration replace incompatible Springfox documentation without losing API documentation behavior.

**Architecture:** Extend the existing Boot transition with a focused, exact-version documentation migration. Keep it atomic through build verification, preserve configuration, and keep repairs scoped to the diagnosed documentation stack.

**Tech Stack:** Python, Pydantic, pytest, OpenRewrite, Maven, Spring Boot/Springdoc.

**Spec:** ../specs/2026-11-21-swagger-compatibility-design.md

Approved for implementation. Work is isolated in the managed swagger-compatibility worktree based on local main c1ed766.

## Global Constraints

- Do not replace the entire Boot wrapper with the native Boot upgrade recipe.
- Boot 3.5 selects an exact stable Springdoc 2.8.x patch at planning time; save it and reuse it on retries.
- Generator remains exactly 6.6.0 with useSpringBoot3=true for the verified path.
- Preserve documentation metadata, route selection, grouping, security and unrelated application code.
- Keep Boot 2 and existing saved-plan behavior compatible. Do not repair Boot 3 by adding javax.servlet or Springdoc 1.8.0.
- Do not treat the annotation-only experiment as a successful migration.

## Review Focus

- Springdoc 2 must not run as a verified standalone prerequisite on Boot 2.
- Pinned artifacts can still contain compiled recipes with floating defaults.
- Deleting a Swagger configuration can hide lost routes, metadata or security settings.
- Property-based versions, BOM ownership and multiple modules must not cause global unrelated edits.
- Successful compilation does not establish application startup or documentation endpoint correctness.

### Task 1: Define and test the executable documentation transition

**Files:** new src/refinery_ai/modernization/documentation.py and tests/test_modernization_documentation.py; inspect recipes/locking.py and cached recipe definitions.

**Interface:** `plan_documentation_upgrade(evidence: ProjectEvidence, target_boot: str, catalog: RecipeCatalogSession, versions: VersionCandidateProvider) -> TransformationSpec | None`; returns a fully frozen focused transformation, None for no applicable documentation stack, or a descriptive ValueError for unsupported/ambiguous inputs.

- [x] Add failing fixtures for Petclinic's Springfox 3.0.0, existing Springdoc 1, compatible Springdoc 2, and no documentation dependency. Assert the chosen artifact/compatible exact patch, generator settings and owner/module scope.
- [x] Add tests rejecting ambiguous module/BOM ownership, unsupported custom WebFlux configuration and unsupported selectors. Assert no plan is silently produced for these cases.
- [x] Audit the pinned SpringFoxToSpringDoc and UpgradeSpringDoc_2 trees, including compiled dependency-changing leaves. Build a bounded executable configuration with exact destination versions; do not assume the Java-only locker already handles introduced coordinates or compiled defaults.
- [x] Verify the focused configuration in disposable Maven fixtures; confirm resolved dependency trees contain the intended Springdoc/Jakarta Swagger stack and no Springfox. Commit the tested helper and fixtures.

### Task 2: Integrate with the full-mode Boot step and saved-plan validation

**Files:** modernization/resolver.py, transformations.py, validation.py, models.py if necessary, openrewrite.py, and corresponding resolver/batching/progress/adapter tests.

**Consumes:** Task 1's `plan_documentation_upgrade` result.
**Produces:** one saved executable Boot/documentation transition, verified after both transformations; existing no-documentation steps unchanged.

- [x] Write a failing resolver/adapter integration test proving Boot 2 -> Boot 3 with Springfox never verifies an invalid intermediate Springdoc 2-on-Boot 2 state or waits for a later step to repair an unbuildable Boot step.
- [x] Bind exact documentation configuration and versions to the existing saved transformation identity. Keep wrapper repair dispatch working; validate any new lock-bearing wrapper explicitly, including target/options consistency. Preserve old serialization and digests.
- [x] Test saved-plan reload, retry without version reselection, tampered child-batch rejection, no-documentation behavior and already-Boot-3-with-Springfox remediation.
- [x] Run resolver, batching, progress and OpenRewrite adapter tests; commit the integrated transition.

### Task 3: Preserve configuration and scope leftover repairs

**Files:** migrations/deterministic_repair.py, a focused documentation repair module if needed, tests/test_ai_repair.py and dedicated documentation fixtures.

**Interfaces:** Existing `configure_openapi_generator_for_springdoc(repository, failure) -> bool` and `DeterministicMigrationRepairer.repair(repository, step, failure) -> VerificationResult` remain public entry points.

- [x] Add failing source fixtures from Petclinic's ApplicationSwaggerConfig: assert equivalent OpenAPI metadata and all-routes selection survive, and the obsolete handler-provider workaround is removed without deleting unrelated beans.
- [x] Add fixtures with custom groups/security and unrecognized Docket expressions: preserve supported semantics or block explicitly with rollback. Do not reuse whole-file deletion as a fallback for this transition.
- [x] Make requiredMode repair generation-aware. Preserve the existing Boot 2 Springdoc regression, reject Boot 3 -> Springdoc 1.8.0, and report a precise diagnostic for an unsupported remaining stack.
- [x] Test generator configuration when useSpringBoot3 is absent, false, or already true, property-backed versions, repeat application and unrelated build failures. Run repair tests and commit.

### Task 4: Verify the production path

**Files:** integration fixtures/tests and this plan's validation record.

- [x] Start from an untouched copy of original Petclinic, not the annotation-pin experiment. Generate a new full-mode Java 21 plan and run the real migration runner with its normal verification, repair and receipt stages.
- [x] Require clean test, inspect dependency mediation for duplicate old/Jakarta Swagger classes, then start the application and verify /v3/api-docs includes expected metadata and Petclinic paths. Verify UI and security-enabled/disabled behavior without weakening security.
- [x] Verify an old saved plan still loads and retries reproducibly. Record any unrelated remaining failure explicitly.
- [x] Run the full backend suite (`OPENAI_API_KEY=test-not-a-real-key PYTHONPATH=src python -m pytest --no-cov -q`), lint, type checks and fresh code review before committing/merging. Use the repository's existing virtual environment.

## Handoff

Recommended execution: native implementation in this chat, followed by one fresh review. The tasks share one migration contract and benefit from keeping the recipe, planner and repair details together. The user approved this design and implementation.

## Validation record (2026-11-21)

- Refinery backend: 728 passed, 1 skipped (`pytest --no-cov -q`). Changed source files pass Ruff and strict mypy; `git diff --check` passes.
- One fresh whole-change review found dependency/generator ownership, Java reference conversion and version-resolution gaps. Regression tests reproduced each gap before fixes; 42 focused documentation cases now pass. No findings remain deferred.
- Existing original saved intent `363a8c2b721c4b8ba525f39b2d85362c` loads with its original digest. Saved-payload round-trip, repeat application, batch tampering and receipt identity are covered by tests. Old failed intents intentionally do not acquire the new transition; generate a new plan.
- Targeted Petclinic replay: 171 tests pass. Resolved stack is Springdoc 2.8.17 with Swagger core/annotations/models Jakarta 2.2.47 and no Springfox or legacy Swagger duplicates.
- Live targeted replay: 23 documented paths; original title/contact/license preserved; Swagger UI and owners API return 200 in both security modes. With security enabled, unauthenticated API and documentation requests return 401.
- Fresh original-source full-mode replay: intent `2934c230b43e4f5281c66cbef5f9acf6`, source revision `517a399cabe4dd7a40c07a81facd599df3cbf9cd`, disposable repository `/private/tmp/refinery-swagger-production-final`. Tooling, Boot 2.7 bridge, Java 21 and the combined Boot/documentation step have passed normal runner verification. Final completion and published endpoint results are recorded below.
- Replay scope: destination selection was fixed to Boot 3.5.16; evidence collection used the minimal collector plus saved dependency inventory to avoid repeating SonarQube/provider analysis. Execution used the production ModernizationRunner and MigrationRunner, normal LangGraph migration, isolated worktrees, deterministic repairs, verification, receipts and publication. No AI repair/provider calls were used. This validates execution of a full-mode plan, not a new end-to-end analyzer/provider run.

Implementation was kept in one commit because the saved-payload contract spans the planner, adapter and receipts. The approved behavior is implemented using bounded saved edits rather than the incomplete upstream compiled Springfox recipe. Unsupported custom MVC shapes remain blocked instead of losing configuration. The method-level RequestMapping repair was extended because original Petclinic route tests required it; class-level annotations are unchanged.

### Published result and remaining outer-runner issue

The normal runner published the verified Boot 3.5.16 / Springdoc 2.8.17 transition (child run `0e7109a58d904c4984bacb59d788ed1a`); its clean test passed all 171 tests. The published repository also passed both live security-mode checks with 23 documented paths, preserved metadata and working UI/API.

The first outer run ended `needs_review` because its lightweight collector omitted dependency inventory. Rechecking with the production ResolvedDependencyCollector confirms jackson-databind-nullable is exactly 0.2.13, satisfying that objective. One independent objective remains: upgrade javax.xml.bind:jaxb-api to 2.3.1. The Java/Jakarta migration removed that coordinate; a version-only completion predicate cannot recognize its replacement/removal. The Swagger implementation does not weaken that predicate or restore an obsolete javax dependency. Therefore this replay proves the Swagger migration and runtime behavior, but does **not** claim the entire outer full-mode run is complete. Follow-up: model dependency objectives superseded by framework/Java transitions with evidence of their replacement or removal.
