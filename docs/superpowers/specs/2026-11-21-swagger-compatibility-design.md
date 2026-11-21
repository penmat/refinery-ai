# Swagger compatibility in full-mode Spring Boot upgrades

Status: approved by the user; implemented in the Swagger compatibility worktree.

## Evidence

The disposable Petclinic replay uses Boot 3.5.16 and Java 21. The existing generator repair changes OpenAPI Generator 5.2.1 to 6.6.0 and enables useSpringBoot3. Its generated DTOs then require Schema.requiredMode.

The resolved dependency tree is:

    springfox-boot-starter:3.0.0
      springfox-oas:3.0.0
        io.swagger.core.v3:swagger-annotations:2.1.2
        io.swagger.core.v3:swagger-models:2.1.2

Schema.requiredMode was added in Swagger annotations 2.2.5. A disposable test adding an explicit 2.2.5 annotation dependency cleared compilation, but application-context tests failed with TypeNotPresentException / ClassNotFoundException for javax.servlet.http.HttpServletRequest through Spring's plugin registries. Therefore an annotation override alone is not an adequate migration fix.

Evidence files: /private/tmp/swagger-dependency-tree.log, /private/tmp/swagger-pin-build.log, /private/tmp/swagger-pin-investigation.py. Original Petclinic and Refinery production code were not modified by this investigation.

## Existing behavior

- modernization/transformations.py upgrades the Boot owner and selected Jakarta packages; it does not migrate Springfox configuration/dependencies.
- configure_openapi_generator_for_springdoc in migrations/deterministic_repair.py recognizes requiredMode but only updates an existing springdoc-openapi-ui dependency to 1.8.0. Petclinic has no such dependency. Applying that Boot 2-era remedy to Boot 3 would also be inappropriate.
- factory.py has profile-path Springfox/Springdoc prerequisites keyed to native Boot recipe names. The modernization resolver's wrapper does not get that behavior.
- The pinned SpringFoxToSpringDoc recipe explicitly leaves Docket conversions needing attention. Existing remove_obsolete_springfox_configuration can delete an entire dedicated Swagger configuration. That is not acceptable evidence of successful documentation migration.

## Approaches

1. Pin newer annotations: smallest compile fix, experimentally insufficient at runtime. Rejected as the complete fix.
2. Targeted documentation migration integrated with the existing Boot wrapper: recommended. Replace Springfox with a compatible Springdoc 2 stack, preserve documentation configuration, regenerate DTOs, and verify the API documentation endpoint.
3. Replace the entire Boot wrapper with the full native Boot recipe: broader scope, not needed for this focused issue and not the user's chosen direction in the previous fix.

## Proposed behavior

Detect Springfox in the affected Maven module and a full-mode Boot 3 destination. Resolve an exact Springdoc release from the documented compatible line during planning and persist it with the transformation. For Boot 3.5 use the 2.8.x line initially, resolving its exact stable patch from repository metadata; never use the documentation site's current Boot 4 starter example or Springdoc 1.8.0. Keep the generator at the already-tested exact 6.6.0 with useSpringBoot3=true for this change.

Perform the Boot/Jakarta transition and documentation-stack transition within the same verifiable step. A standalone Springdoc 2 prerequisite on Boot 2 is invalid; a Boot 3 step that cannot build must not depend on a later documentation step to become viable.

Use focused, pinned OpenRewrite documentation transformations where they cover the input, not the full Boot recipe. Audit their dependency additions/defaults as well as declarative selectors: a pinned recipe artifact alone does not freeze versions selected inside compiled recipes. Persist the complete executable configuration and all destination versions. Do not relax the existing Java lock validation for arbitrary recipes.

Preserve API title, description, version, contact, license, terms, route/package selection, grouping and security declarations. For Petclinic preserve the existing all-routes selection and metadata, and remove its obsolete Springfox handler-provider workaround. Unsupported custom configuration must produce an explicit blocked outcome with rollback, not deletion of the configuration or silent loss of documentation. Do not remove unrelated beans or imports.

Cover existing Springdoc 1 projects separately from Springfox and leave already-compatible Springdoc 2/no-documentation projects unchanged. Initially support the verified single-module Maven MVC case; ambiguous mixed/multi-module owners or WebFlux cases must be identified explicitly rather than globally rewritten.

## Acceptance

A fresh original-source Petclinic run applies the targeted migration, resolves a compatible single Swagger annotation stack, passes clean test, and serves a nonempty /v3/api-docs document containing the existing metadata and Petclinic routes. Verify Swagger UI and both configured security modes without weakening endpoint security. Compilation alone is not acceptance. Record any unrelated remaining migration failure separately; do not claim end-to-end success until the production runner completes.

## Sources checked 2026-11-21

- https://docs.swagger.io/swagger-core/v2.2.46/apidocs/io/swagger/v3/oas/annotations/media/Schema.html — requiredMode since 2.2.5.
- https://springdoc.org/v2/faq.html — Boot 3.5 compatibility includes Springdoc 2.8.x; use an exact resolved patch.
- https://springdoc.org/migrating-from-springfox.html — dependency, annotation, Docket and OpenAPI metadata migration guidance; its current 3.x starter example targets a different Boot generation.

## Implementation decisions

The focused upstream Springfox recipe contains dependency choices inside compiled code and leaves Docket conversion incomplete. This implementation therefore saves a bounded documentation payload on the existing Boot wrapper: exact Springdoc release and provenance, generator 6.6.0, and recognized Java source before/after edits. The payload participates in plan digests, child-batch validation and verified receipts. Java recipe-lock validation is unchanged.

The adapter validates the payload before invoking OpenRewrite, applies it after a successful Boot/Jakarta rewrite, and verifies both changes as one isolated migration step. POM edits preserve the rewritten Boot owner. Retries use the saved versions and reject source drift. Unsupported mixed dependencies, customized dependency ownership, generator management/reporting ownership, non-Spring generators, and unknown Springdoc APIs block explicitly.

The supported Springfox source shape is Petclinic's all-routes Docket with literal ApiInfo/Contact metadata and its exact obsolete handler workaround. Custom selectors, groups, security extensions and modified workaround methods require a separate migration. Springdoc 1 conversion supports the known GroupedOpenApi, SpringDocUtils and ParameterObject moves without changing strings or comments.

The existing diagnostic-gated trailing-slash repair also recognizes method-level RequestMapping declarations; class-level declarations remain unchanged. This was necessary for the original Petclinic controllers to retain their routes.
