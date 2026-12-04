# Zfile Boot runtime compatibility implementation plan

> **For agentic workers:** Use superpowers:executing-plans task-by-task. Parent owns final review, broad checks and commits.

**Goal:** Persist the three runtime-proven Zfile compatibility changes in normal saved Boot plans.

**Architecture:** A bounded source helper recognizes the verified H2/JPA configuration and DriveConfigService→DriveContext injection edge. Optional saved Boot flags select exact source edits; an exact destination-BOM H2 pin guarantees that the URL option is never applied with H2 1.4. Source preflight runs before OpenRewrite, and fresh validation gates application after successful rewrite. Existing plans without the flags retain their behavior.

**Tech stack:** Python, Java lexical tokens, YAML source marks, Maven/OpenRewrite and existing Boot source-edit integration.

**Spec:** Parent-approved design in this task; diagnostic two-file patch at `.refinery/real-project-runs/zfile-runtime-audit/diagnostic-fix.patch`. Twenty-four core runtime observations passed on the disposable diagnostic candidate. The scoped WebDAV policy is independently proven by all 25 baseline observations at diagnostic revision e06ca630ed07ca56b5739e7b7944f179a34b81b6.

## Global constraints

- Only the observed URL receives `;NON_KEYWORDS=KEY,VALUE`; preserve its database path and every other configuration value.
- Only the verified `DriveConfigService.driveContext` field gains fully-qualified `@org.springframework.context.annotation.Lazy`.
- Reject ambiguous source/configuration/version owners before writing. The shared property parser remains unchanged.
- Allow the observed literal `spring.profiles.active: prod` only when no other profile configuration exists.
- No global circular-reference enablement, database connection or database-file mutation.
- Existing H2 1.4 files require manual offline export/import into H2 2; record this limitation in the saved plan.

## Review focus

- Old saved Boot plans must not acquire new behavior.
- H2 1.4 must never receive the new URL option after a failed/no-op dependency rewrite.
- Duplicate URLs, YAML aliases/imports/profiles and foreign datasource ownership must be rejected.
- Foreign injection annotations/types and partially changed source shapes must not be guessed.
- Already-converted inputs must remain idempotent and preserve application bodies.

## Task 1: Bounded source edits

Files: new `src/refinery_ai/legacy_drive_bootstrap_support.py`, `tests/test_legacy_drive_bootstrap_support.py`, observed source fixtures under `tests/fixtures/zfile-bootstrap`.

- [x] Add RED tests for exact URL/field edits, idempotence, javax/jakarta imports, unrelated projects and unsafe ownership cases.
- [x] Implement read-only preparation and post-rewrite H2 ownership validation; apply no writes in the helper.
- [x] Verify focused GREEN and exact preservation against the observed two-file patch.

## Task 2: Saved normal-plan and execution integration

Files: `modernization/boot_companions.py`, `modernization/transformations.py`, `modernization/resolver.py`, `boot_source_support.py`, `openrewrite.py`, focused planning/adapter tests.

- [x] Add RED tests for BOM-backed exact H2 selection, optional flag validation, historical plans, normal resolver selection/manual limitation, dry-run/failure/no-op rewrite preservation.
- [x] Add `h2Version`, `preserveLegacyH2Keywords`, `deferLegacyDriveContext` to new Boot plans for the recognized shape.
- [x] Require successful dependency rewrite and compatible resolved H2 ownership before applying source edits.
- [x] Run focused tests, lint/type checks and request an independent review; parent runs broad checks and normal production replay.

## Task 3: Verified WebDAV policy

- [x] Freeze the original routing/authentication source shapes and proven target policy as fixtures.
- [x] Select exact SaToken 1.46.0 from official Maven metadata for recognized legacy 1.26.0 / current 1.46.0 owners.
- [x] Carry optional `saTokenVersion` and `preserveLegacyWebDavMethods` in normal full plans; historical plans remain unchanged.
- [x] Preserve the admin rule and other firewall hooks; delegate all non-DAV/default methods to the original method policy.
- [x] Require exact destination starter ownership after successful rewrite before adding typed API references.
- [x] Reject unknown source, route and dependency policy owners.

Independent review and the final production replay are parent-owned completion gates.
