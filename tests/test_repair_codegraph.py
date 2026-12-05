import pytest

from refinery_ai.migrations.repair import repair_result


def test_diagnostic_symbols_deduplicates_and_bounds_explicit_symbols() -> None:
    from refinery_ai.agents.repair_codegraph import diagnostic_symbols

    failure = repair_result(
        1,
        stderr=(
            "symbol: method Service.convert()\n"
            "symbol: method Service.convert(int)\n"
            "symbol: class Invoice\n"
            "    at example.Runner.execute(Runner.java:19)\n"
            "    at example.Main.main(Main.java:5)\n"
        ),
    )
    assert diagnostic_symbols(failure) == ("Service.convert", "Invoice", "example.Runner.execute")


class Graph:
    async def query(self, direction: str, symbol: str) -> str:
        assert symbol == "convert"
        if direction == "callees":
            return ""
        return "Two matches for convert\nCaller.java:19\nOther.java:2"


@pytest.mark.asyncio
async def test_graph_prompt_keeps_the_usable_direction_and_is_bounded() -> None:
    from refinery_ai.agents.repair_codegraph import graph_prompt_context

    failure = repair_result(1, stderr="symbol: method convert()")
    prompt = await graph_prompt_context(Graph(), failure, limit=60)
    assert "CodeGraph evidence" in prompt
    assert "Caller.java:19" in prompt
    assert "Two matches" in prompt
    assert len(prompt) <= 60


@pytest.mark.asyncio
async def test_generic_build_failure_has_no_graph_context() -> None:
    from refinery_ai.agents.repair_codegraph import diagnostic_symbols, graph_prompt_context

    failure = repair_result(1, stderr="Failed to execute goal compile")
    assert diagnostic_symbols(failure) == ()
    assert await graph_prompt_context(Graph(), failure, limit=1000) == ""


@pytest.mark.asyncio
async def test_long_caller_evidence_leaves_room_for_callees() -> None:
    from refinery_ai.agents.repair_codegraph import graph_prompt_context

    class LongGraph:
        async def query(self, direction: str, symbol: str) -> str:
            return f"{direction} {symbol} at Example.java:1\n" + "detail " * 1000

    failure = repair_result(1, stderr="symbol: method convert()")
    prompt = await graph_prompt_context(LongGraph(), failure, limit=180)
    assert "callers convert at Example.java:1" in prompt
    assert "callees convert at Example.java:1" in prompt
    assert len(prompt) <= 180


def test_compiler_locations_distinguish_methods_with_the_same_name() -> None:
    from refinery_ai.agents.repair_codegraph import diagnostic_symbols

    failure = repair_result(
        1,
        stderr=(
            "[ERROR] symbol: method convert()\n"
            "[ERROR] location: variable service of type example.Foo\n"
            "[ERROR] symbol: method convert()\n"
            "[ERROR] location: @interface example.Bar\n"
        ),
    )
    assert diagnostic_symbols(failure) == ("example.Foo.convert", "example.Bar.convert")
