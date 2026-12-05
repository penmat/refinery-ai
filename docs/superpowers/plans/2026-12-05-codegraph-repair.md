# CodeGraph Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal** — Add caller and callee evidence to AI repair prompts and let the internal repair model query the candidate worktree's CodeGraph MCP server.

**Architecture** — Share index preparation, symbol selection, and MCP evidence across the internal and CLI backends. Keep one MCP session open through the internal model invocation. Close Refinery's session before starting an external agent, which uses its own configured server.

**Tech Stack** — Python 3.12+, existing MCP SDK, LangChain structured tools, pytest, CodeGraph CLI.

**Spec** — [CodeGraph repair design](../specs/2026-12-05-codegraph-repair-design.md)

## Global constraints

- Work in the managed CodeGraph feature worktree. The repository argument at runtime is the migration's candidate worktree.
- Index only when an AI repair attempt runs. Refresh for each attempt and treat graph failures as optional evidence failures.
- Limit graph context and tool results independently of existing file and diagnostic context. Preserve edit scope, rollback, test-preservation rules, and independent build verification.
- Use the installed CodeGraph CLI and existing Python dependencies. External agents retain their own MCP configuration.
- Use Superpowers TDD for the behavioral tasks. Before the first red test, run the focused existing repair suites to establish a baseline.

## Review focus

- A linked worktree with an index symlink to another checkout must fall back without touching the other checkout. Task 1.
- A stale index after an accepted edit or rollback must be refreshed even with file watching disabled. Task 1.
- One failed graph direction must leave the other direction's evidence usable. Task 2.
- A lookup outside the internal edit allowlist can inform the model, while an out-of-scope replacement still fails validation. Task 3.
- An external agent with no MCP configuration must still receive initial graph evidence and be able to repair. Task 4.

### Task 1 — Prepare an index and scope an MCP session

**Files** — Modify `src/refinery_ai/context_graph/providers/codegraph.py`. Create `src/refinery_ai/context_graph/providers/codegraph_mcp.py` and `tests/test_codegraph_mcp.py`. Extend `tests/test_codegraph.py`.

**Interfaces** — Add `CodeGraphProvider.prepare_index(repository: Path) -> Path`, returning the database path. Add `open_codegraph(repository: Path, settings: Settings) -> AbstractAsyncContextManager[CodeGraphSession | None]` and `CodeGraphSession.query(direction: Literal["callers", "callees"], symbol: str) -> str`.

- [ ] Write failing tests. A scratch repository with a fresh index runs the existing init command. Changing a Java file and restoring its previous bytes still triggers a forced refresh on each subsequent attempt. A symlinked index directory or database triggers no CLI command. Use a fake stdio server to assert the MCP executable starts with the resolved worktree as its working directory and receives the same fixed `projectPath` in query arguments. Parameterize unavailable executable, refresh timeout, MCP initialization timeout, and cancellation during an exchange. Assert fallback for operational failures and child exit after context cleanup.
- [ ] Run `uv run pytest tests/test_codegraph.py tests/test_codegraph_mcp.py -q`. Confirm the new tests fail at the expected missing interface or behavior.
- [ ] Extract index preparation from `collect` and keep its export/version behavior. Apply the existing migration path checks to the index directory and database before a repair prepares an index. Use the existing CodeGraph timeout for index commands and the migration-owned command runner where a lease is active. Use MCP's `stdio_client` and `ClientSession`, explicitly enable `callers,callees`, and bound handshake and requests to 10 seconds each at most. Scope the session lifecycle to one async context. Handle expected graph failures at the operation that raises them so model errors and cancellation propagate correctly. Return only text content and cap each query's output to the configured output limit or 2,000 characters, whichever is lower.
- [ ] Rerun both modules. Expect all tests to pass. Commit the index and MCP changes with their tests.

### Task 2 — Seed repair prompts with diagnostic call paths

**Files** — Create `src/refinery_ai/agents/repair_codegraph.py` and `tests/test_repair_codegraph.py`. Reuse the existing missing-symbol parsing in `src/refinery_ai/agents/ai_repair.py` by moving it to the shared helper if needed.

**Interfaces** — Add `diagnostic_symbols(failure: VerificationResult) -> tuple[str, ...]` and `async def graph_prompt_context(graph: CodeGraphSession | None, failure: VerificationResult, *, limit: int) -> str`. An empty string means there is no graph context to append.

- [ ] Write failing tests. An input containing duplicate Java compiler symbol diagnostics and runtime frames yields at most three distinct symbols in deterministic order, retaining a class qualifier where present. A diagnostic with only a failing build goal yields an empty tuple and zero queries. A fake graph returning ambiguous matches and a failure in one direction yields a prompt containing the usable direction and its locations under `CodeGraph evidence`. Assert that the combined section honors the cap including its heading and that it is empty when there is no evidence.
- [ ] Run `uv run pytest tests/test_repair_codegraph.py -q`. Confirm the new assertions fail.
- [ ] Select symbols from explicit Java method and class diagnostics and relevant Java stack frames. Query each direction in stable order, keep the upstream ambiguity text, and append results up to the smaller of 6,000 characters and the given limit. Keep technical diagnostics in progress/log output when graph evidence is unavailable.
- [ ] Rerun the new module and `tests/test_ai_repair.py` to verify the existing file-selection behavior. Commit the context helper and its tests.

### Task 3 — Connect the internal repair model

**Files** — Modify `src/refinery_ai/agents/ai_repair.py` and `tests/test_ai_repair.py`. Reuse the fake stdio server from Task 1 for the integrated follow-up test.

**Interfaces** — Preserve `AiRepairAgent.repair(repository, step, failure) -> VerificationResult`. Add `async def _invoke_with_codegraph(self, repository: Path, failure: VerificationResult, prompt: str) -> dict[str, Any]`.

- [ ] Write failing tests. Capture the initial prompt and verify caller and callee evidence is present. Have the fake model call the caller tool with a new symbol, consume a real fake-stdio response, and return the same typed proposal used today. Assert that the fixed root cannot be set through model tool arguments, a replacement outside the allowlist still fails, and MCP closes on model failure. Assert that a missing graph still invokes the existing no-tool repair path and that old tests do not launch a real CodeGraph process.
- [ ] Run `uv run pytest tests/test_ai_repair.py -q`. Confirm the integration assertions fail.
- [ ] Call the async graph path from the synchronous repair entry point. Use the current no-tool agent via its synchronous invocation when the session is unavailable. With an active session, create an attempt-local LangChain graph with two async read-only tools backed by `CodeGraphSession.query`, the existing `ToolStrategy(RepairEditProposal)`, and the existing repair tracing metadata. Give the two tools a shared six-call budget per attempt, independent of the initial queries. Keep the session open through `ainvoke` and validate and apply the proposal through the existing path.
- [ ] Rerun `uv run pytest tests/test_ai_repair.py tests/test_repair_backend.py tests/test_repair_codegraph.py -q`. Expect passing tests. Commit the internal integration.

### Task 4 — Give external agents initial evidence and document setup

**Files** — Modify `src/refinery_ai/agents/cli_repair.py`, `tests/test_pi_repair.py`, and `docs/repair-backends.md`.

**Interfaces** — Preserve each adapter's `command() -> list[str]` and the shared `repair(repository, step, failure) -> VerificationResult`.

- [ ] Write failing tests around the shared CLI adapter. A fake executable sees both graph directions and the candidate root on stdin even when it has no MCP configuration. Assert unchanged agent arguments, MCP prefetch cleanup before launch, no configuration files created, and a successful verified source edit. Exercise missing CodeGraph and graph-artifact-only attempts, checking that the former can still edit and the latter is rejected as a source no-op.
- [ ] Run `uv run pytest tests/test_pi_repair.py tests/test_repair_snapshot.py -q`. Confirm the new evidence assertions fail.
- [ ] Prefetch inside the existing repair scope and append common evidence before starting the agent process. Close the prefetch MCP session first. When an index is available, instruct the agent to use the explicit candidate path if its CodeGraph tools are configured. Document external setup, optional behavior, and the advisory treatment of graph evidence.
- [ ] Run `uv run pytest tests/test_codegraph.py tests/test_codegraph_mcp.py tests/test_repair_codegraph.py tests/test_ai_repair.py tests/test_pi_repair.py tests/test_repair_backend.py tests/test_repair_snapshot.py tests/test_repair_test_preservation.py -q` and `uv run ruff check .`. Run the full test suite with `uv run pytest -q` and report any environment-dependent failures.
- [ ] Repeat the real-CLI smoke test in a temporary Git repository with a Java class containing a caller, target, and callee. Verify both directions through the shared client, then modify the call and verify the next session reports the new edge. Check that the source and Git index reflect only the deliberate edit. Commit the CLI integration and documentation.
