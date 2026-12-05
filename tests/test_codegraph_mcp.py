import asyncio
import os
import sys
from pathlib import Path

import pytest

from refinery_ai.config import Settings

SERVER = """
import json, os, pathlib, subprocess, sys, time

arguments = sys.argv[1:]
if arguments[:1] in (["init"], ["index"]):
    pathlib.Path(".codegraph").mkdir(exist_ok=True)
    pathlib.Path(".codegraph/codegraph.db").touch()
    if arguments[0] == "init" and pathlib.Path("install-hooks").exists():
        hooks = pathlib.Path(subprocess.check_output(
            ["git", "rev-parse", "--git-path", "hooks"], text=True
        ).strip())
        hooks.mkdir(parents=True, exist_ok=True)
        (hooks / "post-checkout").write_text("CodeGraph")
    with pathlib.Path(".codegraph/index.log").open("a") as log:
        print(arguments[0], pathlib.Path("Example.java").read_text(), file=log)
    sys.exit(0)

pathlib.Path(".codegraph/server.pid").write_text(str(os.getpid()))
pathlib.Path(".codegraph/daemon-setting").write_text(os.environ.get("CODEGRAPH_NO_DAEMON", ""))
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    if request["method"] == "initialize":
        if pathlib.Path("stall-init").exists():
            time.sleep(120)
        result = {
            "protocolVersion": request["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fixture", "version": "1"},
        }
    elif request["method"] == "tools/list":
        result = {"tools": [{"name": f"codegraph_{direction}", "inputSchema": {"type": "object"}}
                            for direction in ("callers", "callees")]}
    else:
        if pathlib.Path("stall-query").exists():
            pathlib.Path("query-requested").touch()
            time.sleep(120)
        params = request["params"]
        result = {"content": [{"type": "text", "text":
            f"{params['name']}:{params['arguments']['symbol']}:"
            f"{params['arguments']['projectPath']}:{os.getcwd()}"
        }]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""


@pytest.fixture
def codegraph_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    command = bin_dir / "codegraph"
    command.write_text(f"#!{sys.executable}\n" + SERVER)
    command.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=os.pathsep)
    repository = tmp_path / "candidate"
    repository.mkdir()
    (repository / "Example.java").write_text("original")
    return repository.resolve()


def assert_server_stopped(repository: Path) -> None:
    pid = int((repository / ".codegraph/server.pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.asyncio
async def test_graph_uses_candidate_and_refreshes_after_edits(
    codegraph_fixture: Path,
) -> None:
    from refinery_ai.context_graph.providers.codegraph_mcp import open_codegraph

    repository = codegraph_fixture
    settings = Settings(_env_file=None)
    for content in ("original", "edited", "original"):
        (repository / "Example.java").write_text(content)
        async with open_codegraph(repository, settings) as graph:
            assert graph is not None
            for direction in ("callers", "callees"):
                assert await graph.query(direction, "Example.target") == (
                    f"codegraph_{direction}:Example.target:{repository}:{repository}"
                )
        assert_server_stopped(repository)
        assert (repository / ".codegraph/daemon-setting").read_text() == "1"
    assert (repository / ".codegraph/index.log").read_text().splitlines() == [
        "init original",
        "index edited",
        "index original",
    ]


@pytest.mark.asyncio
async def test_graph_skips_a_symlinked_index(codegraph_fixture: Path, tmp_path: Path) -> None:
    from refinery_ai.context_graph.providers.codegraph_mcp import open_codegraph

    outside = tmp_path / "outside"
    outside.mkdir()
    (codegraph_fixture / ".codegraph").symlink_to(outside, target_is_directory=True)
    async with open_codegraph(codegraph_fixture, Settings(_env_file=None)) as graph:
        assert graph is None
    assert list(outside.iterdir()) == []
    assert not (codegraph_fixture / ".codegraph/index.log").exists()


@pytest.mark.asyncio
async def test_cancelled_exchange_closes_the_child(codegraph_fixture: Path) -> None:
    from refinery_ai.context_graph.providers.codegraph_mcp import open_codegraph

    (codegraph_fixture / "stall-query").touch()

    async def lookup() -> None:
        async with open_codegraph(codegraph_fixture, Settings(_env_file=None)) as graph:
            assert graph is not None
            await graph.query("callers", "target")

    task = asyncio.create_task(lookup())
    async with asyncio.timeout(5):
        while not (codegraph_fixture / "query-requested").exists():
            if task.done():
                await task
            await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert_server_stopped(codegraph_fixture)


@pytest.mark.parametrize("failure_mode", ["missing", "index-timeout", "init-timeout"])
@pytest.mark.asyncio
async def test_optional_graph_failures_leave_repair_available(
    codegraph_fixture: Path, monkeypatch: pytest.MonkeyPatch, failure_mode: str
) -> None:
    import subprocess

    from refinery_ai.context_graph.providers import codegraph_mcp

    if failure_mode == "missing":
        monkeypatch.setenv("PATH", str(codegraph_fixture))
    elif failure_mode == "index-timeout":

        def timeout(*args, **kwargs):
            raise subprocess.TimeoutExpired(args[0], 1)

        monkeypatch.setattr(subprocess, "run", timeout)
    else:
        (codegraph_fixture / "stall-init").touch()
        monkeypatch.setattr(codegraph_mcp, "_MAX_REQUEST_SECONDS", 0.5)

    async with codegraph_mcp.open_codegraph(codegraph_fixture, Settings(_env_file=None)) as graph:
        assert graph is None
    if failure_mode == "init-timeout":
        assert_server_stopped(codegraph_fixture)


@pytest.mark.parametrize("outcome", ["accepted", "outside-scope", "model-error"])
def test_internal_repair_exposes_worktree_mcp_without_expanding_edit_scope(
    codegraph_fixture: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    from refinery_ai.agents import ai_repair
    from refinery_ai.migrations.repair import repair_result
    from refinery_ai.models import RecipeRecommendation

    repository = codegraph_fixture
    source = repository / "Example.java"
    step = RecipeRecommendation(
        recipe="example.Migrate",
        reason="upgrade",
        evidence=["build"],
        expected_benefit="passes",
        priority="high",
        confidence=1,
    )
    failure = repair_result(1, stderr=f"{source}:1: error\nsymbol: method convert()")
    observed = []

    class ModelGraph:
        def __init__(self, tools):
            self.tools = {tool.name: tool for tool in tools}

        def invoke(self, inputs, config):
            prompt = inputs["messages"][0]["content"]
            assert "CodeGraph evidence" in prompt
            assert "codegraph_callers:convert" in prompt
            assert "codegraph_callees:convert" in prompt
            callers = self.tools["codegraph_callers"]
            assert set(callers.args) == {"symbol"}
            observed.append(callers.invoke({"symbol": "Other.call"}))
            if outcome == "model-error":
                raise RuntimeError("model failed")
            path = "Other.java" if outcome == "outside-scope" else "Example.java"
            return {
                "structured_response": {
                    "diagnosis": "migration",
                    "summary": "changed",
                    "files": [{"path": path, "content": "fixed"}],
                }
            }

    monkeypatch.setattr(ai_repair, "_repair_model", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        ai_repair, "create_agent", lambda model, *, tools, **kwargs: ModelGraph(tools)
    )
    result = ai_repair.AiRepairAgent(Settings(_env_file=None)).repair(repository, step, failure)
    assert observed == [f"codegraph_callers:Other.call:{repository}:{repository}"]
    assert result.green is (outcome == "accepted")
    assert source.read_text() == ("fixed" if outcome == "accepted" else "original")
    assert_server_stopped(repository)


def test_external_repair_receives_prefetched_evidence_without_agent_configuration(
    codegraph_fixture: Path,
    tmp_path: Path,
) -> None:
    import json

    from test_pi_repair import STEP, agent, executable
    from test_repair_snapshot import repository

    from refinery_ai.migrations.repair import repair_result

    root = codegraph_fixture
    repository(root)
    fake_agent = executable(
        tmp_path,
        """import json, os, sys
from pathlib import Path
pid = int(Path(".codegraph/server.pid").read_text())
try:
    os.kill(pid, 0)
except ProcessLookupError:
    pass
else:
    raise AssertionError("Refinery's MCP prefetch is still running")
Path("source").write_text(json.dumps({"prompt": sys.stdin.read(), "args": sys.argv[1:]}))
""",
    )
    repairer = agent(fake_agent)
    result = repairer.repair(root, STEP, repair_result(1, stderr="symbol: method convert()"))
    assert result.green, result.stderr
    payload = json.loads((root / "source").read_text())
    assert payload["args"] == ["--print", "--no-session"]
    assert f"codegraph_callers:convert:{root}" in payload["prompt"]
    assert f"codegraph_callees:convert:{root}" in payload["prompt"]
    assert not (root / ".pi").exists()
    repairer.rollback_last()


@pytest.mark.asyncio
async def test_partial_index_uses_init_without_touching_shared_hooks(
    codegraph_fixture: Path, tmp_path: Path
) -> None:
    from test_repair_snapshot import git, repository

    from refinery_ai.context_graph.providers.codegraph_mcp import open_codegraph

    main = tmp_path / "main"
    main.mkdir()
    repository(main)
    candidate = codegraph_fixture / "linked"
    git(main, "worktree", "add", "--detach", str(candidate), "HEAD")
    (candidate / "Example.java").write_text("original")
    (candidate / ".codegraph").mkdir()
    (candidate / "install-hooks").touch()
    shared_hooks = main / ".git/hooks"
    before = set(shared_hooks.iterdir())

    async with open_codegraph(candidate, Settings(_env_file=None)) as graph:
        assert graph is not None
    assert (candidate / ".codegraph/index.log").read_text() == "init original\n"
    assert set(shared_hooks.iterdir()) == before
