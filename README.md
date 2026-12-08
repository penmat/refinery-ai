<p align="center">
  <img src="docs/logo.png" alt="Refinery AI logo" width="240">
</p>

# Refinery AI

Refinery AI is a purpose-built software factory for modernizing Java applications. 

It is designed around four properties:

- **Safety:** Refinery uses deterministic changes where it can, and verifies each change with your project's own build before committing it.

- **Data control:** You decide where your code goes. The internal repair mechanism sends a model only the files relevant to a failure, using a local or hosted LLM of your choice. Alternatively, a coding agent such as `pi` or OpenCode can work across the whole project, and can itself be configured to use a local or hosted LLM.
- **Visibility:** A local dashboard shows planning, migration, and verification across each iteration. A modernization assessment, which can be compared against a saved baseline, shows how much progress has been made.
- **Observability:** OpenTelemetry, LangSmith, or both provide detail on each workflow step and model call.

## Architecture

```text
                Modernization Factory
                         │
                   Discovery Loop
                         │
                   Context Graph
                         │
                     Plan Loop
                         │
                OpenRewrite recipes
                  (deterministic)
                         │
                Verification Loop ◄──────────────┐
                         │                       │
               ┌─────────┴─────────┐             │
             GREEN              FAILURE          │
               │                   │             │
       checkpoint, then       Repair Loop ───────┘
          next step       deterministic first, then AI
                          (internal or coding agent)
```

The factory owns migration control flow, verification, acceptance, and retry limits. Repair
attempts have a fixed budget; when it is spent, or a failure repeats, the run stops. LangGraph and
LangChain model calls return validated Pydantic structures at bounded reasoning points.

## How changes reach your code

- **Without `--apply`**, `plan`, `migrate`, and `run` do not modify source. `migrate` runs the
  plan's OpenRewrite recipes as a dry run.
- **With `--apply`**, Refinery requires a clean Git checkout and records a baseline build. Each
  recipe then runs in its own Git worktree under `.refinery/worktrees/<run-id>/`, followed by the
  project's build. Only green steps are checkpointed.
- **After an apply run, your checkout is fast-forwarded to the last verified checkpoint by
  default**, including when a later step failed and was rolled back. Pass `--no-apply-result` to
  keep all verified changes in their worktrees for review instead.
- **AI repair is off by default** for `migrate` and `run`. Enable it with
  `--repair-mode configured-provider`. `run-corpus` enables it by default; disable it there with
  `--no-ai-patching`.

See [Migrations](docs/migrations.md) for the full apply, publish, and resume behavior.
[Independent verification](docs/migration-verification.md) explains how to preserve runtime
behavior with pinned checks and code-agent fallback for unsupported conversions.

## Features

**Discovery and context**
- Detects Maven and Gradle repositories, and inspects modules, Java and test file counts, Maven
  dependencies, Java version, frameworks, Git branch, and worktree state.
- Builds a provider-neutral context graph using CodeGraph for symbols and cross-file
  relationships, plus Spring, database, Kafka, and Redis semantic context.

**Assessment**
- Produces versioned modernization assessments, using a temporary local SonarQube container by
  default for maintainability, risk, and coverage evidence.
- Resolves the effective Maven or Gradle runtime dependency graph and checks it against OSV by
  default.

**Planning**
- Plans by modernization mode (`minimal`, `recommended`, `full`), named profile, or free-text goal.
- Constrains model recommendations to recipes found in pinned OpenRewrite catalogs, and repairs
  contradictory ordering deterministically.

**Execution and repair**
- Runs allowlisted OpenRewrite recipes serially, verifying each with Maven or Gradle without
  invoking a shell.
- Isolates each step in a Git worktree, checkpoints only green builds, and can resume an
  interrupted run.
- Repairs failures with five backends: `internal`, `pi`, `opencode`, `codex`, and `claude`.

**Interfaces and records**
- Interactive chat, an MCP server (stdio or HTTP), and a local read-only monitor dashboard.
- JSON and Markdown records of assessments, plans, runs, and migration events under `.refinery/`.

## Requirements

- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- The [`codegraph`](https://github.com/colbymchenry/codegraph) CLI on `PATH`
- A JDK and Maven or Gradle (or the project's wrappers) for verification. Profile runs also need
  the bridge and target JDKs installed; Refinery finds them through `JAVA_HOME`, `PATH`, SDKMAN,
  and conventional macOS and Linux locations.
- Network access to the configured artifact repositories and to OSV
- Docker, for the default SonarQube assessment (skip with `--no-sonarqube`)
- An API key when using a hosted model; none is needed for Ollama

Optional:

- An installed, authenticated coding agent (pi, OpenCode, Codex, or Claude Code) for the external
  repair backends

External repair backends and resuming a run require macOS or Linux.
<!-- TODO: say whether the rest of Refinery is supported on Windows. -->

## Setup

<!-- TODO: replace YOUR-ORG with the real organization before publishing. -->

```bash
git clone git@github.com:YOUR-ORG/refinery-ai.git
cd refinery-ai
uv sync
uv run refinery version
```

Run all local quality checks with `make check`, or individually:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

## Quickstart

Upgrade a Maven project to Java 21 in three steps. Start from a clean Git checkout.

```bash
# 1. Assess the project. Writes .refinery/assessment.md and .refinery/summary.md.
uv run refinery analyze /path/to/java-project

# 2. Plan the upgrade (Recommended mode). Saves the plan under .refinery/modernization-plans/.
uv run refinery plan /path/to/java-project --target-java 21

# 3. Execute the saved plan. Verified changes are applied to your checkout.
uv run refinery run --repository /path/to/java-project \
  --modernization-plan PLAN_ID --apply
```

Watch progress, or inspect finished runs, in a local dashboard:

```bash
uv run refinery monitor --repository /path/to/java-project
```

## Commands

| Command | Purpose | Details |
| --- | --- | --- |
| `analyze` | Discover, assess, and summarize a repository | [Assessment](docs/assessment.md) |
| `graph` | Build the context graph and ask questions about it | [Assessment](docs/assessment.md#context-graph) |
| `chat` | Chat with the planner model about a repository | [Chat and MCP](docs/chat-and-mcp.md) |
| `mcp` | Serve read-only repository evidence to an MCP client | [Chat and MCP](docs/chat-and-mcp.md) |
| `plan` | Create a mode, profile, or goal-based plan | [Modes](docs/modernization-modes.md), [Profiles and planning](docs/profiles-and-planning.md) |
| `migrate` | Execute one saved plan | [Migrations](docs/migrations.md) |
| `run` | Plan and execute, by mode, profile, or goal | See below |
| `run-corpus` | Run profiles across a corpus of projects | [Corpus runs](docs/corpus-runs.md) |
| `monitor` | Serve the local run dashboard | [Monitor](docs/monitor.md) |
| `version` | Print the installed version | |

`plan`, `analyze`, and `migrate` take the repository as a positional argument; `run` takes it as
`--repository`.

### Three ways to use `run`

| Form | Example | Stops when |
| --- | --- | --- |
| Mode (Maven) | `run --repository P --target-java 21 --apply` | Every executable objective and the final build and tests pass, or a required target is blocked |
| Profile | `run --repository P --profile spring-boot-3.5-java-21 --apply` | The profile has no remaining recommendations, or a failure, repeated plan, no-change migration, or the cycle limit (20) |
| Goal | `run "Upgrade to Java 17" --repository P --target-java 17 --apply` | After a baseline build and an OpenRewrite dry run, for review |

External repair backends (`pi`, `opencode`, `codex`, `claude`) are available on `migrate`, profile
`run`, and `run-corpus`. The goal form does not support them.
<!-- TODO: state whether mode runs support external repair backends. -->

## Safety model

Refinery separates facts, decisions, and effects:

1. Deterministic discovery records observed facts.
2. Context providers collect facts with source provenance; CodeGraph supplies structural facts.
3. The context builder merges provider fragments into a versioned graph.
4. Planning produces typed proposals, limited to recipes from pinned catalogs.
5. Policy code validates plans before execution.
6. OpenRewrite recipes are allowlisted. Without `--apply` they run as a dry run; with `--apply`
   each runs in an isolated worktree.
7. Every step is verified by the project's build. Only green steps are checkpointed, and only
   checkpoints are published.
8. AI repair is opt-in for individual migrations and has a hard attempt budget. Edits that do not
   improve verification are rolled back.
9. The internal repair backend restricts a model to an allowlist of files and validates its typed
   replacements. External coding agents can read the whole project, edit the worktree, and run
   commands.
10. Repeated failures stop the run.

Refinery launches its own subprocesses with explicit argument lists and bounds stored output.
**Git worktrees isolate candidate changes for verification; they do not sandbox commands or
network access.** An external agent runs with the permissions described in
[Repair backends](docs/repair-backends.md#permissions), plus its own trust rules.

Repository investigation runs in a read-only Harness environment. Its shell command checks are
policy guardrails, not OS-level network isolation.

## Current limitations

- Planned migration steps are OpenRewrite recipes only; AI is used for planning and repair, not as
  a planned step type.
- New Gradle mode execution is blocked until recipe artifact pinning and per-module JDK discovery
  are supported. Gradle projects can still use profiles.
- Lightweight Gradle discovery does not parse dependencies or Java toolchains; the dependency
  inspector gets the resolved graph from Gradle itself.
- SonarQube Gradle analysis injects a pinned scanner plugin through a temporary init script when
  the project does not configure `org.sonarqube`. Refinery does not edit target build files.
- Semantic providers do not yet infer deeper Java type resolution, runtime topology, or
  dynamically constructed SQL, topics, and Redis keys.
- OpenRewrite dry runs require the plugin and recipe dependencies to be resolvable by the target
  build.
- Version metadata defaults to Maven Central; private-repository metadata is not guessed.
- Modernization plans cannot be edited or reviewed interactively yet.
- Harness shell checks are not OS-level egress isolation; that needs a future sandboxed execution
  environment.
- No hosted service, pull-request automation, or remote-repository cloning. The monitor and the
  HTTP MCP transport are local servers that bind to loopback by default.

## Documentation

- [Modernization modes](docs/modernization-modes.md): `minimal`, `recommended`, and `full` plans
- [Profiles and planning](docs/profiles-and-planning.md): profiles, goal planning, recipe catalogs
- [Migrations](docs/migrations.md): apply mode, worktrees, publishing, resume
- [Migration execution and recovery](docs/migration-execution.md): graph structure, events,
  recovery guarantees
- [Repair backends](docs/repair-backends.md): internal and external repair, permissions
- [Assessment](docs/assessment.md): `analyze`, SonarQube, OSV, context graph
- [Chat and MCP](docs/chat-and-mcp.md)
- [Monitor](docs/monitor.md)
- [Configuration](docs/configuration.md): settings, Ollama, telemetry
- [Corpus runs](docs/corpus-runs.md): batch and regression runs
- [Library API](docs/library-api.md): `run_tool_loop` and evidence tools

## Package layout

<!-- TODO: add the module behind `refinery_ai.llm` (llm.py or llm/). -->

```text
src/refinery_ai/
├── agents/            # catalog-constrained planner and scoped AI repair
├── cli.py             # CLI boundary
├── config.py          # environment configuration
├── context.py         # typed durable context receipts and artifacts
├── context_graph/     # graph core and built-in evidence providers
├── discovery.py       # deterministic Maven/Gradle inspection
├── factory.py         # workflow and safety gates
├── harness.py         # read-only Harness environment and safe Shell policy
├── inspectors/        # evidence runner and integrations, including OSV and SonarQube
├── migrations/        # migration implementations, selected by execution_type
├── models.py          # shared Pydantic contracts
├── monitor/           # local dashboard server and compiled frontend assets
├── openrewrite.py     # allowlisted OpenRewrite adapter
├── planning.py        # deterministic planner and validation
├── profiles/          # named modernization profiles
├── recipe-knowledge/  # maintained recipe semantics (semantics.yaml)
├── refinery-context/  # sequencing rules supplied to AI planning
├── repair.py          # repair-loop budgets
├── reporting.py       # JSON/Markdown audit output
├── repository.py      # repository environment seam
├── specialists.py     # typed specialist output and deterministic merge
├── tools/             # bounded read-only LLM evidence tools
└── verification.py    # bounded build execution
```

## Roadmap

The next milestone feeds scoped CodeGraph queries into planning and repair and adds fixture-based
real-build integration tests. Further coding agents can join through the same repair contracts,
worktree verification, and checkpoint boundaries.

## License

Apache-2.0
