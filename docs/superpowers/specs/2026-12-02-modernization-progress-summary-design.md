# Compact modernization progress summary

## Intent

Make progress visible without opening workflow nodes. Restore the modernization
score and its change for mode-based runs, alongside the project's Java and Spring
Boot versions.

## Approach

The user selected a compact summary above the workflow graph. A per-cycle history
was considered but adds detail the user does not need. Keeping readings only in
the Analyze node would not provide the requested at-a-glance progress.

## Display and behavior

- Show Component, Starting, and Current columns for JDK, Spring Boot, and
  Modernization score. Include the score's change from the starting measurement.
- Use observed project versions, not the target versions or the JVM running a tool.
- Refresh readings when analysis completes. Keep the last completed reading visible
  while migration or analysis is running, with a last-observed timestamp.
- Treat the first completed analysis as the baseline; initially current equals
  starting. Continue that baseline when the same run resumes.
- Show unavailable readings explicitly; do not invent scores or carry an old version
  into a newer completed analysis that could not determine it.
- Omit Spring Boot for projects where it is not detected in any recorded analysis.
- Retain the existing score breakdown as expandable detail. Only show a numerical
  score change when the scoring profiles and assessed categories are comparable.
- Support modernization and existing profile runs. Historical runs without scores
  remain readable and clearly indicate missing measurements.

## Implementation constraints

Reuse the existing React monitor, event journals, assessment scoring, and scorecard
comparison rules. Carry assessment summaries through modernization analysis events.
Combine the analyzer evidence from the same analysis pass under one scoring profile;
do not substitute one analyzer's partial score for the overall assessment or launch
extra SonarQube/dependency scans merely to populate the display.

## Scope and verification

No per-cycle chart, migration execution changes, or redesigned scoring formula.
Verify backend score propagation and frontend baseline/current rendering, streamed
updates, missing data, incomparable scores, and compatibility with profile runs.
Rebuild the packaged monitor assets so the CLI serves the updated UI.

## Builder decisions

Exact spacing and typography should follow existing monitor styles. Multi-module
projects must not be presented as uniformly upgraded when observed versions differ;
use a concise mixed-version indication when the recorded evidence supports it.
