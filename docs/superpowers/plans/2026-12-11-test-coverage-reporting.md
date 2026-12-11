# Test Coverage Reporting Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans and test-driven development.

**Goal:** Recover JaCoCo line and branch coverage at baseline and final verification, show it alongside the score, and exclude it from the score.

**Architecture:** Reuse the baseline coverage runner for final verification and publish the resulting measurement on the final assessment event. Keep the Sonar analysis and test execution independent of scoring.

**Tech Stack:** Python, Maven, JaCoCo, React, Vitest

**Spec:** docs/superpowers/specs/2026-12-11-test-coverage-reporting-design.md

- [x] Test configured Maven instrumentation and score invariance. Confirm both tests fail before making the changes.
- [x] Test that the final build's coverage reaches the monitor journal and that the scorecard shows measured zero and unavailable independently.
- [x] Reuse the project agent when detected, generate the final XML, and publish the coverage measurement. Remove coverage from scoring and version the policy.
- [x] Run Python and monitor suites, rebuild the packaged monitor, and exercise coverage collection on isolated copies of Pet Clinic.
