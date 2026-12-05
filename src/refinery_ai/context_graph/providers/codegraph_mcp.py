"""Worktree-scoped CodeGraph evidence over MCP."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent

from refinery_ai.config import Settings
from refinery_ai.context_graph.providers.codegraph import CodeGraphError, CodeGraphProvider
from refinery_ai.logging import get_logger
from refinery_ai.migrations.run_store import safe_owned_path

logger = get_logger(__name__)
_MAX_REQUEST_SECONDS = 10


class CodeGraphSession:
    def __init__(
        self, session: ClientSession, repository: Path, *, timeout: int, limit: int
    ) -> None:
        self._session = session
        self._repository = repository
        self._timeout = timeout
        self._limit = limit

    async def query(self, direction: Literal["callers", "callees"], symbol: str) -> str:
        """Return bounded structural evidence for one symbol."""
        try:
            async with asyncio.timeout(self._timeout):
                result = await self._session.call_tool(
                    f"codegraph_{direction}",
                    {"symbol": symbol, "projectPath": str(self._repository)},
                )
        except Exception as error:
            logger.warning("CodeGraph %s query unavailable (%s)", direction, type(error).__name__)
            return ""
        if result.isError:
            logger.warning("CodeGraph returned an error for the %s query", direction)
            return ""
        return "\n".join(item.text for item in result.content if isinstance(item, TextContent))[
            : self._limit
        ].strip()


@asynccontextmanager
async def open_codegraph(
    repository: Path, settings: Settings
) -> AsyncIterator[CodeGraphSession | None]:
    """Prepare current worktree evidence and close the MCP child on exit."""
    repository = repository.resolve()
    timeout = min(_MAX_REQUEST_SECONDS, settings.codegraph_timeout_seconds)
    provider = CodeGraphProvider(
        timeout=settings.codegraph_timeout_seconds,
        output_limit=settings.max_output_characters,
    )
    stack = AsyncExitStack()
    try:
        graph = None
        try:
            safe_owned_path(repository, ".codegraph/codegraph.db")
            # Non-interactive init can install hooks when file watching is unavailable.
            # A linked worktree shares its default hooks directory with the original checkout.
            with TemporaryDirectory(prefix="refinery-codegraph-hooks-") as hooks:
                env = os.environ.copy()
                env.pop("GIT_CONFIG_PARAMETERS", None)
                count = int(env.get("GIT_CONFIG_COUNT", "0"))
                env.update(
                    {
                        "GIT_CONFIG_COUNT": str(count + 1),
                        f"GIT_CONFIG_KEY_{count}": "core.hooksPath",
                        f"GIT_CONFIG_VALUE_{count}": hooks,
                    }
                )
                database = provider.prepare_index(repository, env=env)
            if not database.is_file():
                raise CodeGraphError("CodeGraph did not create an index in the candidate worktree")
            streams = await stack.enter_async_context(
                stdio_client(
                    StdioServerParameters(
                        command=provider.executable,
                        args=["serve", "--mcp"],
                        cwd=repository,
                        env={"CODEGRAPH_MCP_TOOLS": "callers,callees", "CODEGRAPH_NO_DAEMON": "1"},
                    )
                )
            )
            session = await stack.enter_async_context(ClientSession(*streams))
            async with asyncio.timeout(timeout):
                await session.initialize()
            graph = CodeGraphSession(
                session,
                repository,
                timeout=timeout,
                limit=min(settings.max_output_characters, 2000),
            )
        except Exception as error:
            reason = str(error).splitlines()[0][:200] if isinstance(error, CodeGraphError) else ""
            logger.warning(
                "CodeGraph repair evidence unavailable: %s", reason or type(error).__name__
            )
            await _close(stack)
        yield graph
    finally:
        await _close(stack)


async def _close(stack: AsyncExitStack) -> None:
    try:
        await stack.aclose()
    except Exception as error:
        logger.warning("CodeGraph session cleanup reported %s", type(error).__name__)
