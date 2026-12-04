# Generic Migration Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Independent rule work uses superpowers:dispatching-parallel-agents with disjoint file ownership. Steps use checkbox syntax.

**Goal:** Replace corpus-specific production fixes with reusable rules and verified code-agent fallback.
**Architecture:** Versioned migration contracts carry typed capability gaps and independently pinned verification checks from planning through execution and receipts. Existing transactional repair stages handle gaps and runtime failures; reusable source rules discover their own inputs.
**Tech Stack:** Python 3.12, Pydantic, LangGraph, pytest, existing OpenRewrite and coding-agent adapters.
**Spec:** `docs/superpowers/specs/2026-12-04-generic-migration-fallback-design.md` (approved by user).

## Global Constraints

- No corpus identity, expected application names/paths, or pre-recorded application source fingerprints in production decisions.
- Dynamic hashes for source/plan/check integrity remain required; integrity failures never become model fallback.
- Preserve backend selection, budgets, opt-out, original source and verification evidence; no model self-certification.
- Unknown required behavior with no independent verification remains unverified.
- Historical corpus evidence is not evidence of this new code; Shop remains excluded.
- Preserve normal checkout, original artifacts and existing user processes.

## Review Focus

- Checks and gaps cannot disappear in serialization, prerequisite batching, resume or objective satisfaction.
- A green build cannot erase a runtime failure or missing independent check.
- Unsupported syntax reaches the model; path escapes and tampered provenance cannot.
- A candidate cannot improve its score by disabling tests or changing independent expectations.
- Independent examples with renamed/rearranged declarations must exercise real behavior, not just source-string checks.

### Task 1: Versioned migration contract and immutable checks

**Files:** new `src/refinery_ai/migration_contracts.py`, `src/refinery_ai/migrations/contract_verification.py`; models, modernization models/batching/validation/progress/transformations; `tests/test_migration_contracts.py`.
**Interfaces:** `MigrationGap(id, capability, reason, files, required_checks)`; `MigrationCheck(id, command, capabilities, required, timeout, java, inputs)`; `MigrationContract(schema_version=1, gaps, checks)`; `MigrationCapabilityError(capability, reason, files=())` distinct from integrity errors. Optional `migration_contract` on transformation and executable recipe. Empty optional fields omitted from legacy serialization. `CheckResult` details on verification results with defaults omitted.
- [x] RED: invalid paths/duplicate IDs, old digest unchanged, contract carried into batches, altered checks rejected, required gaps prevent version-only satisfaction.
- [x] Implement contracts and identity propagation; checks use argv (no shell), pinned external input hashes and exact named obligations.
- [x] GREEN: new tests plus existing model, batching, validation, progress and recovery tests; commit.

### Task 2: Workflow fallback and verification gates

**Files:** migrations step_execution/repair_execution/execution_state, workflows/migration, agents/cli_repair/ai_repair, new contract_verification helper and workflow tests.
**Interfaces:** `verify_contract(contract, repository, artifacts, build, verifier, environment, agent_applied)` aggregates independent checks and unresolved gaps into `VerificationResult`; model adapter receives typed context in saved recipe and verification details.
- [x] RED: preflight gap invokes configured model; classified recoverable recipe failure invokes model after rollback; unrelated execution failure does not; runtime check failure invokes model despite green build.
- [x] RED: disabled agent, exhausted budget, no checks for a required gap, tampered check inputs, changed original tests, and regressing already-passing checks cannot publish.
- [x] Implement routing, snapshot/rollback boundary, aggregate verification and independent test protection. Keep old build-only flows and transactional stages intact.
- [x] GREEN: workflow, process safety, repairs, resume/publication tests; commit.

### Task 3: Generic planning and retirement of application-specific rules

**Files:** boot_companions, boot_source_support, modernization/resolver/transformations/documentation; retire legacy_drive_bootstrap_support and legacy_webdav_support; OAuth/sequence helper error classification; generic capability discovery module and tests.
**Interfaces:** reusable discovery produces options and `MigrationGap` records, with public library capability IDs (`h2-schema`, `dependency-cycle`, `webdav-policy`, `oauth2-policy`, `hibernate-identifiers`, `api-documentation`). Integrity errors remain exceptions. Root combines records with independent verification configuration.
- [x] RED: independent applications select compatible dependency rules; no application-specific source edits; custom policy yields a gap rather than a terminal plan block.
- [x] Remove corpus-specific modules/options; reject applying retired saved options with actionable replan message while preserving historical deserialization.
- [x] Retain proven library contracts, source-derived OAuth/sequence logic and dependency ownership. Unsupported cases use typed gaps. General H2 edits require proven source identifiers and ownership; uncertain cases defer.
- [x] GREEN: independent fixtures and existing supported converter cases, planning and historical-plan tests; commit.

### Task 4: Remove semantic guesses from deterministic repairs

**Files:** migrations/deterministic_repair and its tests; independent fixtures.
**Interfaces:** deterministic repair still returns changed paths only for supported structural rules. Unmatched application-semantic failures fall through the existing model stage; no canned corpus replacement is supplied.
- [x] RED: arbitrary query/seed/deletion examples remain unchanged when proof is absent; valid generator metadata restores required/readOnly behavior without controller-name inference.
- [x] Remove Petclinic JPQL/SQL substitutions, PetType deletion fix, COMMENT seed synthesis, and deleting unknown Swagger configs. Audit touched semantic repair rules for equivalent unsupported guesses.
- [x] Generalize validation from actual generator/spec/source bindings; preserve optional fields. Add independent positive and ambiguous negative examples.
- [x] GREEN: deterministic repair and model fallback tests; commit.

### Task 5: User-supplied independent verification and reporting

**Files:** config, CLI, corpus_run; new verification manifest loader; tests for CLI/corpus/reporting; README.
**Interfaces:** `Settings.migration_verification_manifest: Path | None`; explicit CLI flag on modernization run; optional corpus project `verification_manifest` resolved relative to corpus file and passed to child. Manifest version 1 lists checks/capabilities; loader freezes external input hashes into contracts before agent execution. No project-name selection in production.
- [x] RED: explicit manifest flows through normal CLI and corpus child, changed check files reject, missing mandatory check remains visible, no flags preserve historical behavior.
- [x] Implement loading, validation, digest binding and reporting of gap/check/model outcomes. No implicit provider change.
- [x] GREEN: CLI, corpus and serialization tests; document reusable contract and opt-out semantics; commit.

### Task 6: Real migrations, branch review and integration

**Files:** eval verification manifests/harnesses and final report; production fixes only when generalizable.
- [ ] Fresh source was frozen and three affected projects attempted. Further migration runs/probes deferred at the user’s explicit request; preserve partial evidence and do not claim new corpus success.
- [ ] Twelve-project execution deferred at the user’s explicit request. Report partial outcomes and the read-only coverage audit; no corpus patches in production.
- [x] Full pytest, Ruff/format/mypy; independent whole-branch review. Important findings fixed with RED/GREEN tests; final integrated checks follow.
- [x] Commit completion report and integrate under the user's existing local-main preference after verification. Preserve evidence worktrees. Final integrated local suite: 1,473 passed, one skipped; Ruff and mypy passed.
