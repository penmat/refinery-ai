# Standard Hibernate Identifiers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox syntax for tracking.

**Goal:** Allow ordinary JPA IDENTITY mappings to use existing build/test verification without manual manifests, then retry Petclinic separately.

**Architecture:** A bounded source classifier recognizes explicit standard IDENTITY declarations. Capability discovery and the resolver use this result without changing saved contracts or bypassing checks. Existing repair and verification execution stay intact.

**Tech Stack:** Python, existing Java lexical helpers, pytest, Maven for the isolated sample run.

**Spec:** `docs/superpowers/specs/2026-12-08-standard-hibernate-identifiers-design.md`

## Global Constraints

- No application names, known source hashes, or corpus-specific production rules.
- Only explicit standard IDENTITY in this increment; retain legacy sequence support.
- Existing plans and explicit verification obligations remain unchanged.
- A passing build/test suite is not independent persistence evidence.
- Preserve the main checkout and user's Petclinic checkout.

## Review Focus

- Mixed mappings: an IDENTITY declaration must not mask custom generators or AUTO.
- Java spelling and ownership: fully qualified names, wildcard imports, comments, strings, and shadowed annotation types.
- Property and inherited field access: classify their declarations without guessing from filenames.
- XML/configuration overrides: do not treat Java annotations as the only owner when alternate mappings are present.
- Execution: known mappings unblock deterministic repair while failed builds and explicit checks still block acceptance.

### Task 1: Recognize ordinary mappings

**Files:** create `src/refinery_ai/hibernate_identity_support.py`, `tests/test_hibernate_identity_support.py`; modify `modernization/boot_capabilities.py`.

**Interfaces:** `standard_identity_files(root: Path) -> list[str]` returns repository-relative declarations only when the entire discovered generated-ID set is supported; otherwise an empty list. Path integrity failures raise.

- [ ] Write tests using real discovery for direct/inherited/property IDs, javax/jakarta, qualified/imported names, mixed generators, alternate XML, unrelated annotations, and comment/string decoys.
- [ ] Run tests with `PYTHONPATH=src /Users/matt/repos/refinery-ai/.venv/bin/python -m pytest tests/test_hibernate_identity_support.py --no-cov -q`; observe missing support failures.
- [ ] Implement bounded recognition and integrate with identifier gap discovery, preserving sequence behavior and source integrity.
- [ ] Run identity, generic capability, and sequence tests; expected all pass. Commit implementation and tests.

### Task 2: Planning, reporting, and repair integration

**Files:** modify `modernization/resolver.py`, `docs/migration-verification.md`; extend `tests/test_hibernate_identity_support.py` and use existing migration runner test utilities.

**Interfaces:** consume Task 1 classifier; add a plan limitation describing build/test-based verification, no schema change to saved contracts.

- [ ] Add failing tests for plan reporting and generic security repair reached from a discovered IDENTITY contract, with failed verification and explicit-check rejection cases.
- [ ] Integrate the limitation and document supported scope and replanning. Keep existing check binding and execution gates.
- [ ] Run relevant tests, then full pytest, Ruff, and mypy. Expected clean results; diagnose and report failures accurately. Commit.

### Task 3: Isolated Petclinic retry and final review

**Files:** add a factual report under `docs/superpowers/reports/`.

**Interfaces:** use the new classifier and current migration runner on a fresh clone at the failed run's verified checkpoint. Recreate the failed Boot destination step with fresh classification; never edit original saved plans.

- [ ] Clone Petclinic locally into a new ignored run directory, recording original/copy revisions and installed tool versions.
- [ ] Build a fresh migration plan for the same Boot target using current classification, retaining original step options and documentation conversion inputs where valid. Record this targeted retry scope.
- [ ] Execute with deterministic repair as in the failed run, capture logs/results/test counts, and stop/report any remaining migration blocker rather than modifying unrelated application behavior.
- [ ] Run full-branch review using the requesting-code-review skill, resolve important findings with failing regression tests first, and verify final checks.
- [ ] Commit the run report and leave the isolated implementation ready for integration; do not merge or publish without instruction.
