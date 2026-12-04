# General migration rules with code-agent fallback

Status: proposed; independent builder check found no important unanswered
questions. Implementation awaits design approval.

## Intent and acceptance

The user requires reusable migrations rather than production fixes keyed to the
benchmark corpus. Deterministic transformations must be justified by discovered
library/API/schema semantics. Application-specific decisions go to the configured
code agent and are independently verified. The corpus remains a regression and
integration test set, never an input to production rule selection.

This replaces the previous strategy of adding exact application fingerprints to
obtain green corpus targets. The previous 12-project evidence remains historical;
it must not be presented as verification of this new implementation. Shop stays
outside the current acceptance scope. Security findings remain separate.

Success requires removing application identity from production decisions, proving
rules on independently constructed examples, exercising agent fallback through
the real workflow, and repeating the applicable corpus verification. A case that
cannot be verified remains needs_review/failed with its reason; corpus totals do
not justify restoring a project-specific shortcut.

## Approaches

1. Replace every narrow transformation with agent work. This removes hardcoding
   quickly but discards useful, provable rules and increases cost and variability.
2. Generalize deterministic rules where semantics can be established; use the
   configured agent for the remaining decisions. This follows the user's stated
   direction and is the recommended design.
3. Build a comprehensive Java semantic migration engine first. This would postpone
   the requested fallback and duplicate existing OpenRewrite capabilities.

The proposed implementation follows approach 2. It reuses OpenRewrite and the
existing transactional repair adapters. A new universal parser or model backend
is outside scope. This document is the reviewable design for that approach.

## Current gaps found in the code

- `legacy_drive_bootstrap_support.py` recognizes Zfile packages, class names and
  fields, and chooses a particular lazy injection edge.
- `legacy_webdav_support.py` recognizes Zfile paths and complete source hashes,
  then inserts a policy for its `/webdav` route.
- `migrations/deterministic_repair.py` contains Petclinic JPQL/SQL substitutions
  and PetType deletion ordering, plus an application-shaped COMMENT seed-ID fix.
  Other edits in the touched compatibility/repair path require the same audit;
  generic-looking text replacements can also change behavior without proof.
- OAuth and Hibernate sequence helpers already discover some source structure.
  Their supported API patterns are narrow, but are not all keyed to corpus names.
  Their property/source restrictions must distinguish limited coverage from unsafe
  inputs rather than treating every unsupported form as a terminal error.
- The resolver catches unsupported conversion `ValueError`s as plan blocks.
  Recipe execution failures also bypass repair. The repair graph currently starts
  only after a failed build, so a green build cannot expose known runtime gaps.
- Agent adapters already support isolated edits, budgets, Git-state checks and
  rollback, but their request and acceptance model centers on build failures.

## Deterministic rule boundary

A rule may depend on public dependency coordinates, verified version ranges,
framework APIs, annotations, discovered declarations and owned configuration.
Library-specific and provider-specific support is legitimate; arbitrary provider
behavior is not assumed equivalent. Discovery derives package/class names, paths,
route prefixes, entity relationships and schema identifiers from each input.

Production must not select behavior using corpus IDs, repository URLs, known
application package/class names, expected application filenames or pre-recorded
whole-source fingerprints. Hashes generated from the current input remain valid
for saved-plan integrity and drift detection. Tests, evaluation fixtures and
historical reports may retain actual project identities.

| Area | Deterministic behavior | Agent boundary |
| --- | --- | --- |
| Framework companions | Use dependency ownership and verified target compatibility for Thymeleaf, MyBatis, JAXB and supported starter replacements. | Unknown API transitions or unresolved semantic compatibility. |
| H2 | Discover H2 owners and literal owned datasource settings; apply a keyword compatibility edit only when mapped identifiers, target keywords and affected schema ownership are established. | Dynamic SQL/configuration or uncertain schema semantics; never guess identifiers. |
| Dependency cycles | Detect a reported cycle and supply relevant declarations/diagnostics. | Choosing an injection edge or changing initialization order; remove the Zfile-specific lazy injection edit. |
| WebDAV/SaToken | Discover the library transition and declared route/filter policy. Retain only independently proven mechanical API substitutions. | Custom firewall/authentication behavior; remove pre-recorded hashes, fixed routes and application policy templates. |
| OAuth | Retain supported API/provider contracts with discovered extractors and preserved source policy. Prove package/class independence. | Custom flow, extraction or policy that cannot be mapped faithfully. |
| Hibernate sequences | Retain the discovered implicit AUTO/default-sequence contract and ownership checks. | Custom generators, unknown schema or configuration semantics. |
| Persistence repairs | Use a semantic mapping only where the actual query/entity relation is unambiguous and supported. | Delete Petclinic query-name substitutions, PetType deletion logic and COMMENT row-ID synthesis; pass diagnostics and original source to the agent. |
| OpenAPI validation/docs | Derive metadata, required/readOnly properties and routes from actual specs/configuration; retain supported structural converters. | Unsupported annotations/DSLs or uncertain semantics. No class-name-to-schema inference and no deletion of unknown Swagger configuration to make a build pass. |

A small supported subset is acceptable if it is a reusable, tested contract.
Broadening a regex or accepting renamed versions of one complete fixture is not
sufficient evidence of generality.

## Typed capability results and planning

Replace capability-related generic exceptions at audited boundaries with explicit
results: not applicable, deterministic transformation, or needs agent. A needs-agent
record carries a stable capability/reason code, relevant paths, source revision,
source/target API versions, evidence and required verification obligations. The
precise model names and module layout are implementation choices.

Keep true integrity and execution-boundary failures terminal: source escaping the
repository, changed saved-plan sources, tampered locks/receipts, invalid ownership
proofs, invalid targets and unavailable required execution capabilities. Do not
catch all exceptions and send them to a model. Ordinary unsupported syntax or a
custom policy is a capability gap, not a security violation.

Save capability gaps alongside the exact migration plan. They must survive Java
prerequisites, report serialization and resume with the existing revision/receipt
checks. A clean build cannot silently clear an unresolved required gap. Dry runs
show deterministic work, agent-required work and missing verification without
calling an agent or mutating source.

## Agent execution and verification

Use the selected existing backend and existing configured budgets, provider,
permissions, timeout and transactional snapshot. No silent backend/provider change.

An explicit migration gap can invoke the agent before/after a deterministic step
as required, without fabricating a compiler failure. A classified recoverable
transformation failure can also invoke it. Unclassified command failures remain
failures. Roll back partial deterministic edits before a preflight fallback unless
the step has an explicitly recorded valid intermediate state; never give the agent
an unrecorded partial source tree.

The agent receives the exact target, original-source context, attempted edits,
capability diagnostics and independently defined verification obligations. Prompts
must not contain canned corpus patches or corpus-specific solution instructions.
Agent-authored changes may of course use the application's real names. Existing
no-test-deletion, no-validation/auth weakening and no-Git-publication requirements
continue to apply and must be checked where machine-verifiable.

Extend verification to accept frozen checks in addition to build/test commands:
static contract checks, application startup checks and runtime regression probes.
The interface is generic; corpus-specific probe implementations stay under evals
or test fixtures and are supplied explicitly by the evaluator, never selected by
application name in production. Plans record check command/configuration, runtime,
timeout and required/optional status. Independently captured baseline expectations
and check definitions live outside the agent-editable candidate.

Required checks gate publication; a green compile or the agent's own assertion
cannot discharge a behavior obligation. Re-run checks after each candidate.
Intermediate repairs may be retained within the existing attempt budget only if
verification improves without regressing an already-passing required check.
Never publish such an intermediate while required checks/gaps remain unresolved.
If required runtime infrastructure or an independent oracle is unavailable, retain
an explicit unverified result instead of treating an agent patch as proof.

With model repairs disabled, report the agent-required gap and respect the opt-out.
With an unavailable backend or exhausted budget, retain diagnostics and the last
verified checkpoint. Reuse current failure/review statuses; no false completion.
Reporting distinguishes deterministic work, agent attempts, executed checks and
unverified behavior, while leaving security/cleanup findings visible separately.

## Saved plans and scope

New plans no longer emit corpus-specific options. Retire the Zfile-specific
execution helpers and their option behavior rather than retaining an active hidden
legacy path. Historical plan/results remain readable. Applying/resuming an old
plan containing retired application-specific behavior must fail clearly and ask
for replanning; never silently reinterpret it or modify its receipts. Unaffected
historical plans retain their current behavior. New optional gap/check data must
be versioned/defaulted to preserve existing plan digests and resume expectations.

No automatic mutation of existing H2 database files, broader Spring Cloud migration
for Shop, new model integration, or universal parser is included.

## Verification and delivery

1. Red/green tests for each replaced rule and typed fallback boundary.
2. Independently authored non-corpus examples; package/class/path/route changes,
   multiple entities/configurations, and negative ambiguous/custom-policy cases.
3. Workflow tests: preflight gap, recoverable transformation failure, build failure,
   runtime-only failure despite a green build, disabled/unavailable agent, budget
   exhaustion, rollback, no false publication, saved-plan retirement and resume.
4. Adversarial candidates cannot remove required checks/tests or change baseline
   expectations to satisfy verification. Report absent/skipped tests explicitly.
5. Re-run the affected real-project migrations with configured Pi and preserved
   independent runtime probes, then the agreed 12-project full corpus. Record fresh
   source provenance, agent use, target/test results and remaining findings.
6. Full Python suite, lint/types, independent code review and honest completion
   report. Preserve the previous evidence worktree and normal checkout while this
   feature is developed in its own managed worktree.

Implementation can be split into small commits within this feature: typed gaps and
verification first, removal/generalization second, real-project validation last.
