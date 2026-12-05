# CodeGraph context for AI repairs

When a Java migration fails verification, give the repair model concrete evidence
about who calls the affected code and what that code calls. The model can use
that evidence to preserve behavior across files and query CodeGraph as new
questions arise during the attempt.

## Approaches

- Refinery-owned agent configuration would register CodeGraph for every external
  invocation and bind it to the candidate worktree. It would make graph tools
  available automatically and require distinct configuration and compatibility
  handling for Codex, Claude, OpenCode, and Pi.
- Agent-owned configuration is the selected approach. Refinery supplies the same
  initial graph evidence to all AI backends. It connects the internal model to
  MCP directly, and each external agent loads CodeGraph through its existing
  configuration. External tool availability depends on that configuration and
  the agent's normal trust and permission rules.

## Repair flow

1. Prepare CodeGraph only when an AI repair attempt starts. Use the candidate
   migration worktree as both the index root and the MCP working directory. Reuse
   CodeGraph's existing index setup and refresh the index for each attempt so
   accepted edits and rollbacks are reflected even when the file watcher is
   unavailable.
2. Select a small, deterministic set of symbols from the current verification
   diagnostics. Prefer explicit method or class names and qualify names when
   diagnostics provide enough detail. Preserve ambiguities reported by CodeGraph.
   When there are no credible symbols, skip the initial queries.
3. Query callers and callees via the CodeGraph MCP server. Add bounded results
   to the prompt alongside the existing diagnostics. Keep file and line
   information and identify the results as structural evidence from the current
   attempt. A failed or empty query leaves any other results usable.
4. Give the internal LangGraph repair model read-only caller and callee tools
   backed by the same MCP session. Bind queries to the migration worktree in
   Refinery, keep the tool arguments focused on symbols, and bound tool calls
   and responses. Keep the session open through the model invocation and close
   it on success, failure, timeout, or cancellation.
5. Pass the same initial evidence to each external repair backend. When the
   agent has CodeGraph configured, the prompt points it at the candidate root
   for further investigation. Each agent owns its MCP process and tool access.

CodeGraph is opportunistic. A missing executable, failed refresh, unavailable
MCP server, or MCP timeout yields a concise diagnostic and lets repair proceed
with the evidence already available. Indexing and MCP requests have bounded
deadlines. Each attempt gets a fresh MCP session. Graph evidence is advisory.
The internal model's editable file allowlist, test preservation, rollback, and
independent verification rules govern repair acceptance. This design covers
AI repair.

## Verification

- Exercise initial caller and callee prompts for internal and external repair
  using failed build diagnostics that name multiple, duplicate, and ambiguous
  symbols.
- Exercise a follow-up call from the internal model against a fake stdio MCP
  server. Check that worktree binding, result limits, cleanup, and structured
  repair proposals hold.
- Cover missing CodeGraph, index and query timeouts, and repeat attempts after
  an edit or rollback. Check that repair still progresses with available
  evidence and that graph artifacts stay outside the candidate source diff.
- Smoke-test a Java fixture with the real CLI and MCP server. CodeGraph 1.6.0
  has already returned both directions on a temporary fixture, including an
  auto-sync warning on one response, so explicit refresh is part of this design.
