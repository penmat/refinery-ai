# Modernization modes

For Maven projects, pass a target JDK to `plan` or `run` and Refinery resolves a saved
destination: concrete target versions and the ordered objectives that reach them. Recommended is
the default mode. Named profiles and goal-based planning are separate options; see
[Profiles and planning](profiles-and-planning.md).

<!-- TODO: state what happens when --goal and --target-java are passed together. -->

```bash
uv run refinery plan /path/to/project --target-java 21
uv run refinery plan /path/to/project --target-java 21 --mode minimal
uv run refinery plan /path/to/project --target-java 21 --mode full
uv run refinery run --repository /path/to/project --target-java 21 --apply
uv run refinery run --repository /path/to/project --modernization-plan PLAN_ID --apply
```

| Mode | Scope | Analysis |
| --- | --- | --- |
| Minimal | Requested JDK and necessary framework compatibility | Build declarations |
| Recommended | Compatibility, security remediation, maintenance patches, selective source improvements | Resolved dependencies and OSV |
| Full | Recommended scope plus opportunities grounded in broader analysis | Dependencies, OSV, SonarQube, and CodeGraph |

## Saved plans

Planning saves immutable JSON and a readable Markdown summary under
`.refinery/modernization-plans/`. Each records concrete targets, rationale, evidence, analyzer
coverage, ordered objectives, and completion criteria.

Execution saves progress separately. Running with `--modernization-plan PLAN_ID` resumes the same
destination; Refinery does not choose new targets on each cycle. Changes to the source made
outside Refinery, or changed execution settings, require a new plan. Plans cannot yet be edited
or reviewed interactively.

Goal and profile planning write a different artifact: a per-run handoff at
`.refinery/plans/<run-id>.json`, which `migrate --plan-id` executes.
<!-- TODO: explain whether mode runs create .refinery/plans/ handoffs for their child migrations. -->

## Security and maintenance upgrades

Security candidates come from Maven repository metadata and are checked against OSV, including
fixes on newer major lines. A declared BOM or direct dependency can be upgraded when its candidate
POM establishes a fixed transitive version. Unknown inheritance or dependency mediation remains an
explicit advisory.

After migration, the resolved graph and advisories are checked again. Newly observed
vulnerabilities are reported for a later plan; the saved scope is not expanded silently.

Maintenance upgrades stay within the existing minor line. Version availability does not prove
compatibility: isolated build and tests must pass before changes are published.

## Framework compatibility

The framework compatibility table is sourced and dated, with exact Spring Boot 2.7.18 and 3.5.16
destinations. These are not claimed to be the latest releases.
<!-- TODO: add the table's as-of date here. -->

Framework migration pins the Maven parent or BOM and applies bounded Jakarta namespace changes
atomically. Further API changes may need a [repair backend](repair-backends.md). Broad recipes with
floating dependency selectors are excluded.

Full mode can plan Spring MVC method-specific mappings (Sonar `java:S4488`) and supported
AssertJ simplifications (`java:S5838`) from a complete scan of the current source. These
are separate optional objectives. Refinery rechecks the recipe scope against the current
source before execution and uses a fresh scan to verify the rule is clear. HTTP mappings
keep their existing route attributes.

Source execution also supports the inspected `UseTextBlocks` and `UseListOf` recipes.

## Coverage and completion

- A blocked required target prevents execution.
- A missing optional analyzer produces a plan with reduced coverage.
- Losing an analyzer needed to prove an executable objective leaves the run incomplete.
- Completion requires every executable objective and the final build and tests to pass.
- Advisory items and coverage gaps remain visible even on completion.
- No analysis services are installed implicitly.

## Limits

- New Gradle mode execution is blocked until recipe artifact pinning and per-module JDK discovery
  are supported. Gradle projects can still use [profiles](profiles-and-planning.md#profiles).
- Version metadata defaults to Maven Central. Unavailable private-repository metadata is not
  guessed.
- Full mode does not replace libraries or rewrite architecture automatically.

## Independent behavior checks

Use `--verification-manifest /path/to/checks.yaml` to attach pinned runtime and
behavior checks to a modernization plan. Unsupported semantic cases use the
configured repair agent, while required checks remain independent. Missing
verification stays unverified. See [Independent migration verification](migration-verification.md).
