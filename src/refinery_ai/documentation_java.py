"""Java lexical spans used by version-two documentation validation."""

import re

LEX = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"""(?:\\[\s\S]|(?!""")[\s\S])*"""'
    r'|"(?:\\.|[^"\\\r\n])*"|\'(?:\\.|[^\'\\\r\n])*\''
    r"|[A-Za-z_$][\w$]*|\d+"
    r"|>>>=|>>=|<<=|>>>|>>|<<|\+\+|--|&&|\|\||==|!=|<=|>="
    r"|\+=|-=|\*=|/=|%=|&=|\|=|\^=|->|::|\.\.\.|[^\s]"
)


def code_only(source: str) -> str:
    return LEX.sub(
        lambda m: " " * len(m[0]) if m[0].startswith(("//", "/*", '"', "'")) else m[0],
        source,
    )


def tokens(source: str) -> list[str]:
    return [m[0] for m in LEX.finditer(source) if not m[0].startswith(("//", "/*"))]
