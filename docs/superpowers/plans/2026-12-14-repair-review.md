# Repair Review Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans and test-driven development.

**Goal:** Review verified repairs once and show informational findings in the monitor.

**Architecture:** Track accepted repair kinds in graph state. Reuse the first
accepted repair's snapshot as the review baseline and invoke Codex before the
checkpoint. Persist structured results with the existing migration events and
render them in the node detail panel.

**Tech Stack:** Python, LangGraph, Codex CLI, React, Vitest.

**Spec:** docs/superpowers/specs/2026-12-14-repair-review-design.md

## Tasks

1. Test opt-in routing, combined repair diff, and unavailable outcomes through
   MigrationRunner and JournalCatalog. Add the policy, snapshot diff, and node.
2. Test clicking Review in the monitor. Add the event type and findings display.
3. Test CLI configuration and corpus forwarding. Wire the options through the
   existing repair settings and document their use.
4. Run Python and monitor checks, rebuild the bundled monitor, and review the
   implementation for rollout and recovery regressions.
