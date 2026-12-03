# Safe Sonar cleanup in existing full mode

User approved automatic cleanup of S1128 (unused imports), S8924 (Mockito mock/when static imports), and S5786 (JUnit5 public visibility). This work starts from main, excludes the staged platform branch, and preserves running applications.

Use deterministic evidence-driven planning rather than asking the LLM to invent recipes or allowing arbitrary Sonar autofixes. Add one bounded source objective containing only recipes for observed supported rules, gated behind all platform compatibility objectives. Reuse immutable plans, normal migration verification, and source-bound complete Sonar evidence for completion. Incomplete scans, unsupported Mockito methods, unsupported recipes, or missing pinned catalog definitions cannot establish support. Missing recipe support remains reported, without blocking unrelated platform migration.

Pinned compiled recipes: RemoveUnusedImports and UseStaticImport from rewrite-java8.90.2; TestsShouldNotBePublic from rewrite-testing-frameworks3.44.0. Static imports permit only exact Mockito mock(..) and when(..) patterns. Keep default JUnit recipe behavior (no protected modifier removal). Use existing type-aware recipes, not text replacements. No stream mutability, dead method deletion, timezone changes, or analyzer coverage repair.

One objective means one analysis cycle after the batch, while existing per-step build/test and rollback gates remain. Tests must show deterministic generation without model suggestions, full-only policy, all-platform dependencies, bounded options, immutable replay, and fresh-scan plus verified-receipt completion. Live validation uses disposable Maven fixtures/app copies, never user checkout edits or live model calls.

Artifact resolution follows the existing Maven execution path. Planning validates the exact inspected catalog coordinate, not network availability; a download failure leaves the step unverified and cannot prove cleanup completion. This preserves normal Maven cache and repository behavior without an extra planning-time download probe.
