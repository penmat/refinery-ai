# Test coverage reporting

Show measured line and branch coverage alongside a modernization run's score. Preserve zero when it comes from a fresh JaCoCo report, and show unavailable where a report or counter is absent. Use the initial baseline and final verification to measure coverage on the source that was tested.

We chose to display coverage independently of scoring. A smaller scoring weight would still penalize migrations that do not change the project's test suite. Bump the scoring policy version so historical scores stay readable and comparisons across policies are withheld.

Use the project's Maven JaCoCo agent when it is already bound and generate XML after the test phase. Otherwise use the existing temporary instrumentation. Keep the existing report freshness and module checks. Final verification still judges the build and tests when coverage cannot be measured.
