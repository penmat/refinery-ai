# Full Remediation Implementation Plan

> Use superpowers:executing-plans for orchestration and test-driven development for each deliverable. Independent security and Sonar modules may be delegated under dispatching-parallel-agents.

**Goal:** Full runs repair supported remaining security findings and account for all source findings.
**Architecture:** Exact deterministic repairs, immutable supplement chain, fresh per-finding reporting.
**Tech Stack:** Python, Pydantic, LangGraph, OpenRewrite, pytest.
**Spec:** docs/superpowers/specs/2026-11-27-full-remediation-design.md

## Global constraints

Keep original plan immutable, graph nodes unchanged, application checkout undisturbed, new code backward-compatible with saved plans. At most three follow-up supplements, globally bounded cycles, exact versions, final tests and rescans mandatory.

## Review focus

- Missing/partial scans cannot clear findings or authorize follow-up.
- Resume cannot attach foreign/tampered supplements or receipts.
- Managed-family repairs cannot mix versions or drift framework destinations.
- Unchanged findings cannot cause unbounded planning or migration loops.
- Every Sonar finding remains visible even without a recipe.

## Tasks

- [x] Security: RED tests then MySQL relocation and verified family remediation; validate exact recipe options and targets.
- [x] Sonar: RED tests then per-finding statuses from baseline/current evidence with supported-plan linkage.
- [x] Supplements: RED tests then immutable provenance chain, effective plan composition, historical digest validation.
- [x] Workflow: RED tests then bounded follow-up, durable attempt tracking, resume and current reporting.
- [x] Integrate, run full suite/lint, review, fix Important findings with regression tests, commit.

## Review and implementation notes

Independent review completed, with regression coverage added for the resulting fixes: child provenance before dispatch, immutable exclusive supplement writes, local dependency-management ownership, exact family-property evidence, missing Sonar evidence, audited rule-to-recipe linkage, moved/duplicate findings, truncated Sonar pagination, blocked-plan reporting, and findings first appearing in final verification. Resolver source effects are normalized only after catalog identity and supported-recipe checks, before applying the audited rule mapping.

Supported managed properties cover Jackson, Log4j, Tomcat, Spring Framework, and PostgreSQL under an unambiguous Spring Boot parent. Imported BOMs and conflicting explicit overrides remain unsupported. Only Sonar java:S6126 currently has an audited source-recipe mapping; other findings remain explicitly reported. Follow-ups require complete fresh dependency and Sonar evidence and keep Java/Spring Boot destinations unchanged.

No live Petclinic migration or OpenAI planner request was made during implementation. The recipe option descriptors were checked against the pinned rewrite-maven artifact; actual live Maven migration behavior remains for the next end-to-end run.

## Final verification

- Full pytest suite: 878 passed, 1 skipped (145.42 seconds).
- Ruff check of src and tests: passed.
- Mypy of modernization package, modernization workflow, and Sonar client: passed (23 source files).
- git diff --check: passed.
- Changes retained in the isolated full-remediation worktree; not merged to main.
