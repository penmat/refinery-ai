# Repair backends

When a recipe's build fails, Refinery first tries deterministic repair. If that fails and AI
repair is enabled, the selected backend gets the failed recipe and the build diagnostics.

## Defaults

| Command | AI repair by default | Enable / disable |
| --- | --- | --- |
| `migrate` | Off | `--repair-mode configured-provider` |
| Profile `run` | Off | `--repair-mode configured-provider` |
| `run-corpus` | On | `--no-ai-patching` |

The default backend is `internal`. Each attempt has a budget (`REFINERY_MAX_REPAIR_ATTEMPTS`,
default 3).

## Backends

| Backend | What it sees | How it changes code |
| --- | --- | --- |
| `internal` | The build failure and a narrow allowlist of relevant files | Returns typed file replacements, which Refinery validates; out-of-scope or unsafe proposals are rejected |
| `pi`, `opencode`, `codex`, `claude` | The whole migration worktree | Runs in the worktree, investigates across files, edits directly, and can run build commands |

```bash
uv run refinery migrate /path/to/java-project --apply \
  --repair-mode configured-provider --repair-backend internal
```

External backends are available on `migrate`, profile `run`, and `run-corpus`. The goal-only form
of `run` does not support them.

## Using an external agent

The agent must already be installed, authenticated, and configured. Confirm that a one-shot
invocation works outside Refinery first. Refinery does not install agents or manage credentials.
External backends require macOS or Linux, because they use POSIX process groups.

```bash
# Use an installed agent with its configured model.
uv run refinery migrate /path/to/java-project --apply \
  --repair-mode configured-provider --repair-backend pi
uv run refinery migrate /path/to/java-project --apply \
  --repair-mode configured-provider --repair-backend opencode
uv run refinery migrate /path/to/java-project --apply \
  --repair-mode configured-provider --repair-backend codex
uv run refinery migrate /path/to/java-project --apply \
  --repair-mode configured-provider --repair-backend claude

# Override the model using the selected agent's model identifier.
uv run refinery run --repository /path/to/java-project \
  --profile spring-boot-3.2-java-17 --apply \
  --repair-mode configured-provider --repair-backend opencode \
  --coding-agent-provider custom-provider --coding-agent-model custom-model

# Use the agent's own permission settings instead of Refinery's managed flags.
uv run refinery run-corpus /path/to/corpus.yaml --repair-backend codex \
  --coding-agent-permissions inherit
```

Use `--pi-executable`, `--opencode-executable`, `--codex-executable`, or `--claude-executable`
for a binary outside `PATH`. Each option has an environment equivalent; see
[Configuration](configuration.md). CLI options take precedence, and corpus runs forward these
settings to each child profile run.

### Models

Model IDs must match the selected agent. Leaving `--coding-agent-model` unset keeps the agent's
configured default.

- **pi** accepts separate provider and model overrides.
- **OpenCode** accepts `provider/model`, or combines the separate overrides into that form.
- **Codex and Claude** accept a model override and use the provider configured in their own
  installation. `--coding-agent-provider` is rejected for them.

`REFINERY_REPAIR_MODEL` applies only to internal repair.

## Permissions

`--coding-agent-permissions managed` is the default:

| Backend | Refinery's managed permissions |
| --- | --- |
| `pi` | Existing non-interactive behavior; no separate permission override |
| `opencode` | `--auto`, keeping explicitly configured denials |
| `codex` | `--ask-for-approval never` and `--sandbox workspace-write` |
| `claude` | `--permission-mode dontAsk`, allowing the `Read,Edit,Write,Bash,Glob,Grep` tools |

`inherit` omits these permission, approval, and sandbox flags but keeps one-shot execution and
model overrides. It does not provide an interactive approval bridge; a permission denial counts as
a failed attempt.

Refinery never uses blanket sandbox or permission-bypass flags. If an agent version does not
support these flags, the attempt fails explicitly rather than falling back to broader permissions.
Codex's workspace sandbox can block dependency downloads and writes outside the project; configure
the agent or environment for those builds as needed.

**Agents can read the whole project and run commands.** Git worktrees isolate candidate changes
for verification; they do not sandbox commands or network access. The agent's own trust rules
still apply.

## How attempts run

- The agent receives migration context and build diagnostics on stdin, in a fresh session per
  attempt.
- Every adapter sets both the working directory and `PWD` to the candidate worktree.
- pi, Codex, and Claude disable session persistence. OpenCode always runs with `--standalone`, a
  private server owned by the repair process; it may keep its normal local session history, but
  Refinery never resumes it.
- Each attempt is limited by `REFINERY_COMMAND_TIMEOUT_SECONDS` (default 900) and bounded output
  capture. Timeouts and cancellation terminate the agent's process group before rollback.

An attempt fails, and its partial source edits are reverted, on any of: nonzero exit, missing
executable, timeout, unexpected staging or commits, or no source changes.

### CodeGraph evidence

When the CodeGraph CLI is installed, Refinery refreshes the index in the candidate migration
worktree before each AI repair attempt. It adds bounded caller and callee evidence for symbols
from the failure diagnostics. The internal backend can query CodeGraph over MCP during the
attempt. Its existing editable file scope still applies.

External backends receive the same initial evidence. For interactive graph queries, configure
CodeGraph MCP in the agent's own settings. Give its local stdio server the
`CODEGRAPH_MCP_TOOLS=explore,callers,callees` environment setting to expose both directions,
and allow the MCP tools under the agent's normal permission rules. The local server command is

```bash
codegraph serve --mcp
```

See [CodeGraph agent setup](https://github.com/colbymchenry/codegraph#supported-ai-agents)
for the configuration for your agent. If CodeGraph only lists `codegraph_explore`, use it for
call-path questions. Repairs continue with available diagnostics when CodeGraph cannot
provide evidence.

## Acceptance

Refinery verifies each candidate independently and reverts it unless verification improves. It
keeps prior recipe changes and accepted repairs, including files the agent added or deleted. Only
a green checkpoint can be published. Choosing an external agent never silently falls back to
internal repair.
<!-- TODO: define "improves" (e.g. fewer compile errors, build gets further, fewer failing tests). -->

## Optional repair review

Enable review for a migration, profile run, modernization run, or corpus run.

```bash
uv run refinery migrate /path/to/java-project --apply \
  --repair-backend codex --review-after both
```

Use `--review-after ai` for accepted AI repairs, `deterministic` for accepted
deterministic repairs, or `both` for either kind. Review runs once per matching
step after verification passes and before the checkpoint. A step that needed
both kinds of repair uses one review of the combined diff.

Review is off by default. It uses the backend selected by `--repair-backend`,
including its configured model or provider override. Codex runs in a fresh
read-only session and can inspect the checkout. The internal model, Pi, Claude
and OpenCode review the supplied diff without editing tools. Internal review
requires an enabled internal repair mode. The legacy `--review-agent` and
`REFINERY_REVIEW_AGENT` settings are accepted for compatibility. Backend
selection is controlled by `--repair-backend`. Runs configured under the
previous split settings with a disabled internal backend and Codex review
require a fresh run with an enabled review backend.

In the migration workflow, select **Review** to see the reviewer, repair kinds,
and findings with file and line numbers. A timeout or invalid response is shown
as unavailable. Review is informational by default and the verified migration continues.

### Automatically repair review findings

Set `--review-repair-attempts 2` to allow up to two follow-up edits across the
migration run, including resumed invocations. Enabling follow-up edits requires
review. Refinery sends findings to the selected repair backend. The internal
backend uses the configured repair model and limits follow-up edits to eligible
files named in the findings. It requires an enabled `--repair-mode`. External
backends use the corresponding coding agent. Review and editing run in
separate sessions using that backend.

Refinery verifies each edit before reviewing the updated patch. It stops the
loop when no findings remain, a finding repeats, the budget is exhausted, or an
agent or verification fails. Repeated findings are identified by file and
normalized message, ignoring line shifts. Refinery keeps the latest verified
version and records the reviews and repair attempts in the monitor.

## Local models

For internal repair, `--repair-mode local` requires `REFINERY_OLLAMA_BASE_URL` to resolve to
`localhost`, `127.0.0.1`, or `::1`. For a remote Ollama endpoint, use `configured-provider`.

For an external agent, configure a local provider in the agent itself and use
`--repair-mode configured-provider`. Refinery cannot see an external agent's effective endpoint, so
strict `local` mode applies only to internal repair. Planner model configuration is independent of
repair.
