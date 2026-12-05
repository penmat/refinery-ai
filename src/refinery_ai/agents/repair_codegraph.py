"""Diagnostic-driven CodeGraph evidence shared by AI repair backends."""

from __future__ import annotations

import re

from refinery_ai.context_graph.providers.codegraph_mcp import CodeGraphSession
from refinery_ai.models import VerificationResult

_NAME = r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*"
_COMPILER_SYMBOL = re.compile(
    rf"\bsymbol:[ \t]+(?P<kind>class|method)[ \t]+(?P<name>{_NAME})[^\r\n]*"
    rf"(?:\r?\n[^\r\n]*?\blocation:[ \t]+"
    rf"(?:(?:class|@?interface)[ \t]+|variable[ \t]+{_NAME}[ \t]+of type[ \t]+)"
    rf"(?P<owner>{_NAME}))?"
)
_JAVA_FRAME = re.compile(rf"^[ \t]*at[ \t]+({_NAME})\([^()]+\.java:\d+\)", re.MULTILINE)
_MAX_SYMBOLS = 3
_MAX_PROMPT_CHARACTERS = 6000


def diagnostic_symbols(failure: VerificationResult) -> tuple[str, ...]:
    """Prefer explicit compiler diagnostics, then source locations in Java frames."""
    diagnostics = f"{failure.stderr}\n{failure.stdout}"
    compiler_symbols = []
    for kind, name, owner in _COMPILER_SYMBOL.findall(diagnostics):
        if kind == "method" and owner and "." not in name:
            name = f"{owner}.{name}"
        compiler_symbols.append(name)
    symbols = dict.fromkeys((*compiler_symbols, *_JAVA_FRAME.findall(diagnostics)))
    return tuple(symbols)[:_MAX_SYMBOLS]


async def graph_prompt_context(
    graph: CodeGraphSession | None, failure: VerificationResult, *, limit: int
) -> str:
    """Return graph evidence ready to append to a repair prompt."""
    if graph is None:
        return ""
    evidence = []
    for symbol in diagnostic_symbols(failure):
        for direction in ("callers", "callees"):
            result = await graph.query(direction, symbol)
            if result:
                evidence.append(result)
    if not evidence:
        return ""
    header = "\n\nCodeGraph evidence\n"
    separator = "\n\n"
    available = min(limit, _MAX_PROMPT_CHARACTERS) - len(header)
    joined = separator.join(evidence)
    if len(joined) > available:
        per_result = (available - len(separator) * (len(evidence) - 1)) // len(evidence)
        if per_result <= 0:
            return ""
        joined = separator.join(result[:per_result].rstrip() for result in evidence)
    return header + joined
