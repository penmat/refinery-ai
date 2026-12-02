# Reconcile modernization progress with fresh evidence

The user approved fixing obsolete dependency objectives and re-evaluating original advisories after the Petclinic Java 21 migration. Keep immutable saved destinations and existing graph nodes.

## Approach

Reconcile mutable progress against fresh evidence rather than editing saved plans or adding repair recipes. A removed optional dependency maintenance target is satisfied only when the original complete inventory contained it, the current complete inventory and declarations/owners no longer contain it, and a successful parent-bound migration receipt verifies the current revision. This also covers replacement with a different coordinate without asserting that an arbitrary replacement is compatible; final build/tests remain mandatory. Required targets, BOM/parent targets, missing/partial scans, and unexplained disappearance stay unsatisfied.

Apply these new absence proofs only to Maven: Gradle currently lacks complete declaration/unresolved-edge coverage. For a package still declared or resolved but missing from vulnerability evidence, retain an unverified advisory. Refresh advisory status from the latest evidence even when an interrupted child fails before the normal progress check.

Recheck dependency security advisories against active findings on the same package across all current versions/modules. Clear only the original advisory IDs when absent under a complete current scan. Keep surviving IDs visible with current coordinates. Outages retain an explicitly unverified advisory. Other advisory categories keep existing semantics.

## Reporting and limits

Replace recognized resolver-generated historical security limitations with current advisory reasons in the run result; retain all unrelated limitations and all newly detected findings. Do not mutate plan serialization/digests, change security remediation, implement dynamic replanning, or repair Sonar findings.

## Validation

Regression tests cover removal/replacement, unchanged or partially removed packages, declared-but-unresolved packages, missing baseline/current scan/receipt, failed verification, same advisory on another package, withdrawn findings, newly introduced advisories, saved-plan immutability, and final build failure.
