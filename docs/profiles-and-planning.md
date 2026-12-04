# Profiles and planning

Besides [modernization modes](modernization-modes.md), Refinery can plan toward a named profile or
a free-text goal. Both use the catalog-constrained planner described below.

## Goal-based planning

Run the planner, save its audit report, and print its recipe recommendations:

```bash
uv run refinery plan \
  /path/to/java-project \
  --goal "Upgrade this application to Java 17" \
  --target-java 17
```

The planner also writes a migration handoff to `.refinery/plans/<run-id>.json`, which
[`migrate`](migrations.md) executes.

## Profiles

A profile keeps recommendations within a defined target. Profiles live under
`src/refinery_ai/profiles/`.

| Profile | Target | Notes |
| --- | --- | --- |
| `spring-boot-3.2-java-17` | Java 17, Spring Boot 3.2, Springdoc 2.5 | Permits prerequisite migrations; excludes upgrades beyond these versions |
| `spring-boot-3.5-java-21` | Java 21, Spring Boot 3.5 | Platform versions and compatibility prerequisites only |

```bash
uv run refinery plan /path/to/java-project --profile spring-boot-3.2-java-17
uv run refinery migrate /path/to/java-project --profile spring-boot-3.2-java-17 --apply
```

`spring-boot-3.5-java-21` deliberately excludes optional language modernization such as records,
pattern matching, switch expressions, text blocks, `var`, and virtual threads. Those remain
separate choices rather than side effects of the platform upgrade.

The selected profile is stored with the plan. `migrate` rejects a different profile, which
prevents executing a plan against the wrong target. Reaching a profile's target may take more than
one plan and migrate cycle.

## Profile runs

`run --profile` repeats analyze, plan, and migrate until the profile has no remaining
recommendations:

```bash
uv run refinery run \
  --repository /path/to/java-project \
  --profile spring-boot-3.2-java-17 \
  --apply
```

- Runs are limited to 20 cycles by default; change this with `--max-cycles`.
- SonarQube runs on the first cycle and again only when Maven or Gradle dependency inputs change.
  Otherwise the last result is carried into the new assessment.
- A failed migration, a repeated plan, or a migration with no published change stops the loop for
  review.

## JDK selection

Refinery picks a JDK for each command without changing your shell.

1. Baseline verification starts with the first planned Java target, then works back toward the
   declared source JDK until the unchanged project builds.
2. That JDK runs the early migrations.
3. After each Java upgrade, verification and later migrations switch to the new target JDK.

SDKMAN installations are found under `$SDKMAN_DIR/candidates/java` (or
`~/.sdkman/candidates/java`). If a required major version is not installed, the run stops with an
actionable error.

## Recipe catalogs

Planner recipe definitions come from the declarative YAML catalogs in
`openrewrite/rewrite-migrate-java` and `openrewrite/rewrite-spring`. Source repositories and
runtime artifacts are pinned to matching releases, so planning cannot drift from execution. Each
definition keeps its source repository, release, artifact coordinate, and file path.

Normalized catalogs are cached under `.refinery/cache/recipe-sources/`, and later plans read the
cache without contacting GitHub. Use `--refresh-recipe-catalog` to download fresh definitions.

The catalog connection verifies TLS with the bundled CA roots. Where TLS is intercepted in
development, `--no-catalog-verify-ssl` (or `REFINERY_RECIPE_CATALOG_VERIFY_SSL=false`) disables
verification for that request, and Refinery prints a warning.

## Recipe knowledge and scheduling

At load time Refinery expands composite recipes recursively and writes a knowledge snapshot to
`.refinery/cache/recipe-knowledge.json`. It records transitive effects with their full recipe
path, artifact provenance, compatibility facts, and fingerprints of the source catalog and the
maintained semantic rules.

The deterministic scheduler uses this graph to correct contradictory planner ordering. For
example, a Spring Boot composite that transitively sets Java 17 must come before the recipes that
establish the profile's final Java 21 build and plugin state.

Profiles also declare a canonical recipe for each measurable target:

- If the model omits an unsatisfied target, Refinery adds its canonical recipe.
- If a target recipe's transitive effect would undo another target, the scheduler adds that
  target's finalizer to the same plan.

Facts that recipe composition cannot reveal, such as supported Java ranges and build-tool runtime
requirements, live in `src/refinery_ai/recipe-knowledge/semantics.yaml`, with links to upstream
documentation. This keeps discovered recipe behavior separate from maintained compatibility
policy.

## How the planner uses the catalog

The full catalog is not placed in the prompt. The planner gets bounded tools to list recipe
categories, search compact summaries, and inspect one exact definition. A recommendation is
accepted only if a catalog tool returned that recipe during the current planning run.

OpenAI-backed planners use the Responses API, so models can combine configured reasoning effort
with these tools. Ollama uses its OpenAI-compatible Chat Completions endpoint.

## Learning from failed steps

Later planning runs read retained failed-step records as repository-specific evidence. Previously
failed recipes are shown to the planner and excluded from the next plan, so planning continues
with the remaining useful migrations.

Maintained sequencing rules live as Open Knowledge Format concepts under
`src/refinery_ai/refinery-context/` and are supplied to every AI planning run. Each rule is
Markdown with YAML front matter. Add generally applicable lessons there as migration behavior is
discovered.
