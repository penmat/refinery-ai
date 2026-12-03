# Safe Sonar Cleanup Implementation Plan

> Execute inline with superpowers:executing-plans; independent final review.

**Goal:** Automatically address the approved22 low-risk findings through existing full-mode machinery.
**Architecture:** One deterministic source objective, pinned type-aware recipes, exact bounded options, existing verified migration batches and complete fresh Sonar rechecks.
**Tech Stack:** Python/Pydantic, OpenRewrite, pytest, Maven/JUnit5.
**Spec:** docs/superpowers/specs/2026-12-02-sonar-safe-cleanup.md

## Constraints and review focus
Full mode only; do not alter staged branch or main. Reject broad Mockito patterns, incomplete or stale scans, missing recipe artifacts, unsupported Mockito methods, and fabricated recipe/rule associations. Preserve JUnit4, protected and inherited test behavior through audited recipe defaults. No successful disposition without verified receipts and absence from fresh complete scan. Keep platform-before-cleanup order and resume identity.

## Task1: deterministic cleanup capability
- [x] Add failing tests in tests/test_sonar_cleanup.py for objective generation without planner suggestions, ordering, scan guards, recipe option validation, and completion.
- [x] Add pinned compiled catalog entries in modernization/data/core-recipes.json. Extend source rule bindings and exact option validation. Implement source_cleanup.py factory consuming ProjectEvidence and catalog; integrate resolver after platform objectives. One source objective, only observed supported rules.
- [x] Run targeted tests RED then GREEN; extend actual adapter configuration tests and recipe execution fixtures where needed.
- [x] Run full suite, lint/types, disposable application/fixture execution, and independent review. Fix important findings with regression tests.
- [x] Commit isolated branch and report verified results. No merge requested.

## Execution ledger

- Baseline: main5428dfc,898 passed1 skipped. Initial feature tests:8 failed2 passed (missing capability), then14 passed.
- Live disposable Parking API replay:4 recipe steps each passed clean test builds. Diff inspected:8 reported imports removed,11 Mockito calls converted,3 BeforeAll visibility modifiers removed; obsolete Mockito import removed as a consequence. Remaining stream/time/dead-code findings left unchanged. No live Sonar rescan was performed by this replay; runtime completion still requires one.
- Review fixes: model suggestions could bypass deterministic gates; added stale/partial/receipt/recommended-mode regressions RED then GREEN. Covered-cleanup report absence now requires verified objective progress; unsupported Mockito methods remain unsupported.66 targeted tests pass.
- Final: Ruling: no separate planning-time Maven availability probe. Keep existing artifact resolution during execution; exact catalog pins are required, and failed downloads cannot produce verified receipts. Cost if unavailable: cleanup execution reports failure rather than a planning advisory. All three pinned artifacts were exercised successfully locally.

- Final verification: full suite918 passed1 skipped;21 cleanup regressions passed including the additional initial full-plan ordering case. Ruff, format, diff checks, and mypy (150 source files) pass. Disposable JUnit4/JUnit5/protected/cross-package inheritance fixture rewrite and tests pass. Main and staged-profile branch remain unchanged.
