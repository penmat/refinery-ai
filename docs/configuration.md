# Configuration

Settings use the `REFINERY_` prefix and can be placed in `.env`; see `.env.example`. CLI options
take precedence over environment settings.

## Models

| Setting | Default | Purpose |
| --- | --- | --- |
| `OPENAI_API_KEY` | none | OpenAI API key, from the environment or `.env` |
| `REFINERY_PLANNER_MODEL` | `openai:gpt-5.6-luna` | Planner and chat model; `openai:` and `ollama:` identifiers |
| `REFINERY_REPAIR_MODEL` | `openai:gpt-5.6-luna` | Internal repair model; `openai:` and `ollama:` identifiers |
| `REFINERY_OLLAMA_BASE_URL` | none | Local or remote Ollama endpoint, such as `http://localhost:11434` |

## Repair

| Setting | Default | Purpose |
| --- | --- | --- |
| `REFINERY_REPAIR_MODE` | `disabled` | `disabled`, `local`, or `configured-provider` |
| `REFINERY_REPAIR_BACKEND` | `internal` | `internal`, `pi`, `opencode`, `codex`, or `claude` |
| `REFINERY_REVIEW_AFTER` | `off` | `off`, `ai`, `deterministic`, or `both` |
| `REFINERY_REVIEW_TIMEOUT_SECONDS` | `120` | Time limit for each review agent invocation |
| `REFINERY_REVIEW_REPAIR_ATTEMPTS` | `0` | Maximum automatic review repairs per migration run. Zero keeps review advisory |
| `REFINERY_MAX_REPAIR_ATTEMPTS` | `3` | Repair-loop attempt limit |
| `REFINERY_CODING_AGENT_MODEL` | agent's default | Model override for an external agent |
| `REFINERY_CODING_AGENT_PROVIDER` | agent's default | Provider override (pi and OpenCode only) |
| `REFINERY_CODING_AGENT_PERMISSIONS` | `managed` | `managed` or `inherit` |
| `REFINERY_<AGENT>_EXECUTABLE` | found on `PATH` | Agent binary, e.g. `REFINERY_CODEX_EXECUTABLE` |

See [Repair backends](repair-backends.md) for how these interact.

## Execution

| Setting | Default | Purpose |
| --- | --- | --- |
| `REFINERY_COMMAND_TIMEOUT_SECONDS` | `900` | Timeout for each build command and each external-agent repair attempt |
| `REFINERY_CODEGRAPH_TIMEOUT_SECONDS` | `900` | CodeGraph indexing timeout |
| `REFINERY_ALLOW_DIRTY_WORKTREE` | `false` | Permit apply mode with uncommitted changes |
| `REFINERY_RECIPE_CATALOG_VERIFY_SSL` | `true` | Verify TLS when downloading recipe catalogs |

<!-- TODO: add the setting that controls the state directory (normally .refinery), if there is one. -->

## Assessment

| Setting | Default | Purpose |
| --- | --- | --- |
| `REFINERY_DEPENDENCY_ANALYSIS_ENABLED` | `true` | Resolve dependencies and query OSV |
| `REFINERY_DEPENDENCY_RESOLUTION_TIMEOUT_SECONDS` | `900` | Maven/Gradle dependency graph timeout |
| `REFINERY_MAVEN_DEPENDENCY_PLUGIN_VERSION` | `3.11.0` | Pinned dependency-tree plugin |
| `REFINERY_OSV_API_URL` | `https://api.osv.dev` | OSV service base URL |
| `REFINERY_OSV_TIMEOUT_SECONDS` | `30` | Timeout for each OSV request |
| `REFINERY_OSV_VERIFY_SSL` | `true` | Verify OSV TLS certificates using the bundled CA store |
| `REFINERY_SONARQUBE_ENABLED` | `true` | Attempt temporary local SonarQube analysis |
| `REFINERY_SONARQUBE_IMAGE` | `sonarqube:26.8.0.126808-community` | Pinned Community Build image |
| `REFINERY_SONARQUBE_IMAGE_PULL_TIMEOUT_SECONDS` | `1800` | Initial image download timeout |
| `REFINERY_SONARQUBE_STARTUP_TIMEOUT_SECONDS` | `180` | Temporary server startup timeout |
| `REFINERY_SONARQUBE_ANALYSIS_TIMEOUT_SECONDS` | `900` | Scanner and compute-task timeout |
| `REFINERY_SONARQUBE_GRADLE_SCANNER_VERSION` | `7.2.2.6593` | Pinned temporary Gradle scanner plugin |

## Telemetry

| Setting | Default | Purpose |
| --- | --- | --- |
| `REFINERY_OTEL_ENABLED` | `false` | Export workflow and LiteLLM telemetry over OTLP/HTTP |
| `REFINERY_OTEL_SERVICE_NAME` | `refinery-ai` | OpenTelemetry service name |
| `REFINERY_OTEL_ENDPOINT` | `http://localhost:4318` | OTLP/HTTP base endpoint; signal paths are added automatically |
| `REFINERY_OTEL_HEADERS` | none | Comma-separated, URL-encoded OTLP headers such as `Authorization=Basic%20...` |
| `REFINERY_OTEL_INCLUDE_CONTENT` | `false` | Include prompts, responses, tool arguments, and binary content in spans |
| `LANGSMITH_API_KEY` | none | LangSmith API key, exported for LangChain tracing |
| `LANGSMITH_TRACING` | `false` | Enable LangChain and LangGraph tracing to LangSmith |
| `LANGSMITH_PROJECT` | none | Optional LangSmith project name |
| `LANGSMITH_ENDPOINT` | LangSmith default | Optional endpoint for regional or self-hosted deployments |

## Local and remote Ollama

Refinery can run its planner, chat, and internal repair against open models on local or remote
Ollama instances:

```dotenv
REFINERY_PLANNER_MODEL=ollama:gemma4:latest
REFINERY_REPAIR_MODEL=ollama:gemma4:latest
REFINERY_OLLAMA_BASE_URL=http://localhost:11434
```

For a remote instance, set `REFINERY_OLLAMA_BASE_URL` to its URL and use
`--repair-mode configured-provider`; `--repair-mode local` requires a local endpoint.

No `OPENAI_API_KEY` is needed for this setup. Model capability still matters: planning uses tools
and structured output, and repair must reliably return typed, file-scoped replacements. The two
model settings are independent, so you can plan locally and repair with a hosted model, or the
reverse.

## OpenTelemetry

Telemetry is off by default. Point Refinery at any OTLP/HTTP receiver:

```dotenv
REFINERY_OTEL_ENABLED=true
REFINERY_OTEL_ENDPOINT=http://localhost:4318
REFINERY_OTEL_SERVICE_NAME=refinery-ai
```

Workflow instrumentation and direct LiteLLM calls share the same trace and meter providers. They
emit phase spans and token-usage metrics, plus LiteLLM request latency, errors, and cost when the
provider supplies it.

Prompt and response content is excluded by default. Set `REFINERY_OTEL_INCLUDE_CONTENT=true` only
when the destination and its retention policy are appropriate for repository content.

Refinery also emits `refinery.llm.tokens` and `refinery.llm.requests` with the dimensions
`refinery.phase`, `refinery.run.id`, `refinery.plan.id`, and, during AI repair,
`refinery.repair.attempt`. The bundled
[`grafana/refinery-llm-dashboard.json`](grafana/refinery-llm-dashboard.json) dashboard uses them to
separate planning from repair usage and show repair attempts.

For a hosted OTLP endpoint such as Langfuse, set `REFINERY_OTEL_HEADERS` to the URL-encoded
authorization header the service provides. Library code can enable the same integration with
`configure_telemetry(Settings())` before running an agent or calling `run_tool_loop`.

## LangSmith

LangSmith tracing can be enabled independently in the same `.env` file:

```dotenv
LANGSMITH_API_KEY=your-key
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=refinery-ai
```

The CLI exports these values before constructing LangChain agents or invoking LangGraph, so you
don't need to source them in your shell.
