# Chat and MCP

## Chat

Chat with the configured LLM using the retained Markdown reports and all read-only repository
evidence tools. Type `exit` or `quit` to end the session.

```bash
uv run refinery chat /path/to/java-project
```

Chat uses the planner model. Configure it with `REFINERY_PLANNER_MODEL` and, for Ollama,
`REFINERY_OLLAMA_BASE_URL`. See [Configuration](configuration.md).

## MCP server

Expose the same bounded, read-only evidence catalog to any MCP client. Each tool includes a
purpose description and, where relevant, argument descriptions so a model can choose and call it
accurately.

Over stdio, configure the client to launch:

```bash
uv run refinery mcp /path/to/java-project
```

Over Streamable HTTP:

```bash
uv run refinery mcp /path/to/java-project --transport http
```

The HTTP transport binds to loopback by default and serves MCP at `http://127.0.0.1:8000/mcp`.
Use `--host` and `--port` to change the address.

<!-- TODO: state whether the HTTP transport has any authentication. If it has none, say so here. -->

Binding to `0.0.0.0` exposes the server to every machine that can reach yours on the network. Do
that only in a trusted environment.
