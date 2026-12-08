# Standard Hibernate identifiers without manual verification setup

Status: approved for implementation and an isolated Petclinic retry on 2026-12-08.

## Intent and chosen approach

Ordinary Spring Boot applications should not need a custom verification manifest
solely because they use standard generated database IDs. The user selected
recognizing supported mappings and relying on the application's existing build
and tests. Automatically capturing persistence behavior with independent runtime
probes was considered and deferred because it requires substantially more machinery.

This is a small extension to migration capability classification and reporting.
The first increment supports explicit JPA `GenerationType.IDENTITY`, including
IDs inherited from a mapped superclass. Existing supported legacy sequence
handling remains available. Expanding support to other sequence configurations
is outside this increment; this boundary is the implementation proposal.

## Current behavior and cause

`modernization/boot_capabilities.py` treats generated identifiers as an unresolved
capability unless the narrow legacy Hibernate sequence helper recognizes them.
Ordinary IDENTITY mappings therefore receive an unbound `hibernate-identifiers`
gap. `migrations/repair_execution.py` stops before any deterministic or AI repair
when such a gap has no required checks.

The reported Petclinic run has an inherited IDENTITY mapping and an existing
generic security repair that was never reached. Petclinic is a regression case,
not a production selection rule.

## Proposed behavior

- Classify ordinary explicit IDENTITY mappings from JPA declarations and imports,
  independent of repository, package, class, field, or filename. Support both
  javax and jakarta persistence annotations, field/property access, and mapped
  superclass declarations within the supported source forms.
- Only recognize a repository as supported when all discovered generated-ID
  mappings are understood. An IDENTITY entity must not hide a second entity with
  AUTO, a named/custom generator, an unsupported sequence, or conflicting mapping
  metadata. XML overrides and ambiguous declarations remain explicit gaps.
- Do not emit a missing independent-verification obligation solely for a
  recognized ordinary IDENTITY mapping. Run the existing baseline and migrated
  build/test verification and allow the existing repair stages to operate.
- Report that these mappings rely on the application's build and existing tests;
  do not describe them as independently runtime-verified or infer persistence
  coverage from a green build. Do not synthesize passing checks. Missing or
  skipped tests are not evidence of identifier behavior.
- Continue honoring explicitly supplied verification checks and unrelated
  capability gaps. Custom mappings retain the existing independent-check path.
- Use new plans for the changed classification. Existing saved plans, hashes,
  receipts, and historical results are not rewritten or silently reinterpreted.

No application source, schema, generator strategy, database, or test assertion is
changed by this classification. It is a documented verification policy based on
recognized mappings and existing tests, not proof of every production database
configuration or business invariant.

## Implementation and verification

Reuse the existing source-boundary checks and Java lexical utilities where
sufficient. Keep recognition in a focused helper, with planning/reporting
integration in the existing modernization path. Exact helper names and test
organization are builder choices. No new database provisioning, agent, CLI flag,
or generic Java parser framework is required.

Use test-driven development for independent examples with different names,
direct/inherited IDs, supported annotation spellings, and mixed/custom/ambiguous
negative cases. Check comments and strings cannot manufacture a supported
mapping; preserve path-integrity failures and existing sequence behavior.

Add workflow coverage demonstrating that a supported IDENTITY plan reaches the
generic security repair without an external manifest, still rejects failed
verification, and retains explicitly configured checks. Validate reporting and
saved-plan behavior. Then exercise the relevant Petclinic migration in a fresh
isolated copy; report actual compilation/test outcomes and any remaining blockers
without changing the user's migration checkout.

The original Refinery checkout, existing migration runs, and running processes
remain untouched. Development belongs in the managed
`hibernate-standard-identifiers` worktree.
