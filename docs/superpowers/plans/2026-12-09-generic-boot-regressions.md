# Generic Boot Regression Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Execute inline; one final independent review.

**Goal:** Restore generic migration behavior and prove historical Petclinic passes again.
**Architecture:** Small source-aware repair modules consumed by the existing deterministic repair stage. Existing verification and rollback remain authoritative.
**Tech Stack:** Python lexical Java analysis, pytest, Maven/JDK 21.
**Spec:** docs/superpowers/specs/2026-12-09-generic-boot-regressions-design.md

## Global Constraints
No application-specific production selection, no weakened/removed tests, no broad EntityManager.clear(), no changes to originals, no model calls. Unsupported semantics remain unchanged and visible as build failures.

## Review Focus
Annotation/import shadowing; ambiguous entity/column ownership; native SQL and string/comment decoys; nested/parameterized MVC routes and security conditions; bulk deletion with callbacks/cascades/versions or unrelated managed state.

### Task 1: Source-derived query and route repairs
**Files:** new migrations/java_source.py, migrations/boot_semantic_repair.py, tests/test_boot_semantic_repair.py; modify migrations/deterministic_repair.py.
**Interfaces:** repair_boot_semantics(repository: Path, diagnostic: str) -> tuple[str, ...], returning descriptions after bounded edits.
- [ ] Add failing renamed-domain fixtures for mapped JPQL and diagnosed MVC routes plus refusal cases (native SQL, absent/ambiguous mappings, custom path matching, shadowed imports).
- [ ] Run focused pytest; confirm positive behavior fails while refusals pass.
- [ ] Implement source analysis and integrate with existing Boot repair dispatch.
- [ ] Run focused tests and existing generic/AI repair tests; commit.

### Task 2: Real replay and remaining preservation regressions
**Files:** tests/test_boot_semantic_repair.py, repair modules as needed, docs/superpowers/reports/2026-12-09-generic-boot-regressions.md.
**Interfaces:** current MigrationRunner with fresh contract and deterministic repair; isolated historical source copy.
- [ ] Retry the same Boot 3.5.16 step from verified Java21/Boot2.7.18 checkpoint, using final committed code.
- [ ] Reproduce any remaining failure with a generic failing test, then fix only source-supported semantics and rerun.
- [ ] Require 171 original tests plus 7 existing DTO/deletion preservation tests; record no skipped original tests and unchanged original checkout.

### Task 3: Final verification and review
**Files:** report, plan and scope documentation.
**Interfaces:** unchanged production runner; final reviewer consumes full branch diff and evidence.
- [ ] Run full pytest, Ruff and mypy; inspect results.
- [ ] Request one independent whole-branch review; regression-test important findings and run final checks.
- [ ] Commit report and leave managed worktree ready without merging/publishing.
