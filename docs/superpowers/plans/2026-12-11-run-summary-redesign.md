# Run summary redesign implementation plan

The supplied run summary mockup is the design reference. Apply it to modernization runs in the React monitor. Keep journal compatibility and use the existing project report, workflow graph, activity, migrations, and findings report.

## Summary

- [x] Update the App tests for project-first identity, verified and blocked outcomes, and navigation to recorded evidence. Verify the new expectations fail on the baseline.
- [x] Give modernization runs the breadcrumb header and collapsible run history. Show the verified verdict independently of outstanding findings, and keep the blocking reason for incomplete upgrades.
- [x] Build the before/current comparison, score card, coverage cards, and compact run details from journal data. Only claim measured values and distinguish absent evidence from zero.
- [x] Put findings, changes, the workflow and event timeline, tests, and token usage behind accessible tabs. Retain access to historical findings and child migrations.

## Verification

- [x] Run the monitor tests, typecheck, build, and inspect the desktop and narrow layouts with representative journal data. Include rebuilt package assets with the source change.
