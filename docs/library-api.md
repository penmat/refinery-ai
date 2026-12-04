# Library API

## `run_tool_loop`

`run_tool_loop` takes `{role, prompt}` messages and typed Python functions. It derives JSON schemas
from the function signatures, executes requested calls, appends their results, and continues until
the model answers or the turn limit is reached.

```python
from refinery_ai.llm import run_tool_loop

def find_service(name: str) -> dict[str, str]:
    """Find a service by name."""
    return {"name": name, "owner": "platform"}

result = run_tool_loop(
    [{"role": "user", "prompt": "Who owns the billing service?"}],
    tools=[find_service],
    max_turns=4,
)
print(result.content)
```

To export telemetry from library code, call `configure_telemetry(Settings())` first; see
[Configuration](configuration.md#opentelemetry).

## Repository evidence tools

Persisted inspector results and the normalized context graph can be exposed as bounded, read-only
tools. Evidence collection stays outside the model-controlled loop.

```python
from pathlib import Path

from refinery_ai.llm import run_tool_loop
from refinery_ai.tools import RepositoryEvidenceTools

evidence = RepositoryEvidenceTools(Path("/path/to/java-project"))
result = run_tool_loop(
    [{"role": "user", "prompt": "Trace the Order API to its dependencies and risks."}],
    tools=evidence.tools(),
    max_turns=8,
)
print(result.content)
```

The catalog includes repository overview, symbol inventory, symbol search and explanation,
callers, callees, dependencies, dependents, finding search, and bounded inspector results. Missing
assessments, graphs, or call-level evidence produce explicit coverage information, so the model
does not mistake absent evidence for proof that a relationship does not exist.

These are the same tools that `chat` and the [MCP server](chat-and-mcp.md) use.
