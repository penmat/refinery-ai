"""Conservative, token-aware conversion of the corpus's Swagger annotations.

Only literal metadata in the four supported annotations is accepted. This is a
source transformation, not a Java resolver: ambiguous names and unknown legacy
metadata fail explicitly instead of losing documentation behavior.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_LEGACY = "io.swagger.annotations."
_TARGET = "io.swagger.v3.oas.annotations."
_MAPPING = {
    "ApiOperation": ("Operation", {"value": "summary", "notes": "description"}),
    "ApiParam": ("Parameter", {"value": "description"}),
    "ApiModelProperty": ("Schema", {"value": "description"}),
}
_IMPORTS = {
    "Tag": _TARGET + "tags.Tag",
    "Tags": _TARGET + "tags.Tags",
    "Operation": _TARGET + "Operation",
    "Parameter": _TARGET + "Parameter",
    "Schema": _TARGET + "media.Schema",
}
_SUPPORTED = {"Api", *_MAPPING}
# Other Swagger 1.x names that a wildcard import can resolve.
_LEGACY_NAMES = _SUPPORTED | {
    "ApiImplicitParam",
    "ApiImplicitParams",
    "ApiModel",
    "ApiModelProperty",
    "ApiResponse",
    "ApiResponses",
    "Authorization",
    "AuthorizationScope",
    "BasicAuthDefinition",
    "OAuth2Definition",
    "Contact",
    "Example",
    "ExampleProperty",
    "Extension",
    "ExtensionProperty",
    "ExternalDocs",
    "Info",
    "License",
    "ResponseHeader",
    "Scope",
    "SecurityDefinition",
    "SwaggerDefinition",
    "Tag",
}
_LEX = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"""(?:\\[\s\S]|(?!""")[\s\S])*"""'
    r'|"(?:\\.|[^"\\\r\n])*"|\'(?:\\.|[^\'\\\r\n])*\''
    r"|[A-Za-z_$][\w$]*|\d+|[^\s]"
)
_STRING = re.compile(r'"(?:\\.|[^"\\\r\n])*"')


@dataclass(frozen=True)
class _Token:
    text: str
    start: int
    end: int


def _tokens(source: str) -> list[_Token]:
    return [
        _Token(m.group(), m.start(), m.end())
        for m in _LEX.finditer(source)
        if not m.group().startswith(("//", "/*"))
    ]


def _comments(source: str) -> str:
    # Moving comments ahead of the replacement keeps line comments from eating
    # the generated annotation while retaining their exact contents.
    return "".join(
        m.group() + "\n" for m in _LEX.finditer(source) if m.group().startswith(("//", "/*"))
    )


def _qualified(tokens: list[_Token], start: int) -> tuple[str, int]:
    parts = [tokens[start].text]
    end = start + 1
    while end + 1 < len(tokens) and tokens[end].text == ".":
        parts.extend((".", tokens[end + 1].text))
        end += 2
    return "".join(parts), end


def _arguments(tokens: list[_Token], start: int) -> tuple[list[list[str]], int]:
    if start >= len(tokens) or tokens[start].text != "(":
        raise ValueError("Unsupported legacy annotation without literal arguments")
    stack = [")"]
    parts: list[list[str]] = [[]]
    pairs = {"(": ")", "{": "}", "[": "]"}
    for index in range(start + 1, len(tokens)):
        value = tokens[index].text
        if value in pairs:
            stack.append(pairs[value])
        elif value in (")", "}", "]"):
            if value != stack.pop():
                raise ValueError("Unsupported unbalanced legacy annotation")
            if not stack:
                return parts, index + 1
        if value == "," and len(stack) == 1:
            parts.append([])
        else:
            parts[-1].append(value)
    raise ValueError("Unclosed legacy annotation")


def _members(parts: list[list[str]], allowed: set[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for part in parts:
        if len(parts) == 1 and part and part[0].startswith('"'):
            name, value = "value", part
        elif len(part) >= 3 and part[1] == "=":
            name, value = part[0], part[2:]
        else:
            raise ValueError("Unsupported legacy annotation argument shape")
        if name not in allowed or name in result:
            raise ValueError(f"Unsupported or duplicate legacy annotation member: {name}")
        result[name] = value
    return result


def _literal(value: list[str]) -> str:
    if len(value) != 1 or not _STRING.fullmatch(value[0]) or value[0].startswith('"""'):
        raise ValueError("Unsupported legacy annotation value; a string literal is required")
    # Java translates Unicode escapes before lexing. Structural escapes could
    # change quote/comment boundaries and cannot safely use this bounded lexer.
    for escape in re.finditer(r"(?<!\\)(?:\\\\)*\\u+([0-9a-fA-F]{4})", value[0]):
        if chr(int(escape[1], 16)) in '"\\\r\n':
            raise ValueError("Unsupported structural Unicode escape in annotation")
    return value[0]


def _convert(name: str, parts: list[list[str]]) -> tuple[str, set[str]]:
    if name != "Api":
        target, mapping = _MAPPING[name]
        members = _members(parts, set(mapping))
        args = ", ".join(f"{mapping[key]} = {_literal(value)}" for key, value in members.items())
        return f"@{target}({args})", {target}
    members = _members(parts, {"value", "tags"})
    fallback = _literal(members["value"]) if "value" in members else '""'
    tags: list[str] = []
    if "tags" in members:
        values = members["tags"]
        if values[0] == "{" and values[-1] == "}":
            inner = values[1:-1]
            if inner and inner[-1] == ",":
                inner = inner[:-1]
            for index, value in enumerate(inner):
                if index % 2:
                    if value != ",":
                        raise ValueError("Unsupported legacy annotation tag array")
                else:
                    tags.append(_literal([value]))
        else:
            tags = [_literal(values)]
    tags = [tag for tag in tags if tag != '""']
    # Api.value is only a fallback tag; it is not a description. Swagger 1.x
    # removes a leading slash from this legacy field.
    if not tags and fallback != '""':
        tags = [re.sub(r'^"(?:/|\\u+002[fF]|\\0?57)', '"', fallback, count=1)]
    if not tags:
        raise ValueError("Unsupported legacy Api without a nonempty literal tag")
    annotations = [f"@Tag(name = {tag})" for tag in tags]
    if len(annotations) == 1:
        return annotations[0], {"Tag"}
    return "@Tags({" + ", ".join(annotations) + "})", {"Tag", "Tags"}


def _is_request_body_parameter(
    tokens: list[_Token],
    start: int,
    end: int,
    imports: dict[str, set[str]],
    declarations: set[str],
) -> bool:
    """Inspect only the contiguous annotations/modifiers on this parameter."""
    previous: dict[int, tuple[int, str]] = {}
    for index in range(start):
        if tokens[index].text != "@":
            continue
        name, stop = _qualified(tokens, index + 1)
        if stop < len(tokens) and tokens[stop].text == "(":
            _, stop = _arguments(tokens, stop)
        previous[stop] = (index, name)
    names: list[str] = []
    cursor = start
    while cursor:
        if tokens[cursor - 1].text == "final":
            cursor -= 1
        elif cursor in previous:
            cursor, name = previous[cursor]
            names.append(name)
        else:
            break
    cursor = end
    while cursor < len(tokens):
        if tokens[cursor].text == "final":
            cursor += 1
        elif tokens[cursor].text == "@":
            name, cursor = _qualified(tokens, cursor + 1)
            names.append(name)
            if cursor < len(tokens) and tokens[cursor].text == "(":
                _, cursor = _arguments(tokens, cursor)
        else:
            break
    spring_body = "org.springframework.web.bind.annotation.RequestBody"
    if spring_body in names:
        return True
    if "RequestBody" not in names:
        return False
    explicit = imports.get("RequestBody", set())
    if explicit and explicit != {spring_body}:
        return False
    resolved = spring_body in explicit or (
        "org.springframework.web.bind.annotation.*" in imports.get("*", set())
    )
    if resolved and "RequestBody" in declarations:
        raise ValueError("Unsupported ambiguous Spring RequestBody annotation name")
    return resolved


def convert_annotations(source: str) -> str:
    """Convert supported Swagger 1.x annotations, rejecting unsafe source shapes."""
    tokens = _tokens(source)
    imports: dict[str, set[str]] = {}
    imported_legacy: set[str] = set()
    wildcard = False
    edits: list[tuple[int, int, str]] = []
    import_indices: set[int] = set()
    first_import: int | None = None
    package_end = 0
    for index, token in enumerate(tokens):
        if token.text == "package":
            _, end = _qualified(tokens, index + 1)
            if end < len(tokens) and tokens[end].text == ";":
                package_end = tokens[end].end
        if token.text != "import":
            continue
        if first_import is None:
            first_import = token.start
        name, end = _qualified(tokens, index + 1)
        if end >= len(tokens) or tokens[end].text != ";":
            # Static Swagger imports are outside the supported annotation forms.
            if name == "static" and index + 2 < len(tokens):
                static_name, _ = _qualified(tokens, index + 2)
                if static_name.startswith(_LEGACY):
                    raise ValueError("Unsupported static legacy annotation import")
            continue
        import_indices.update(range(index, end + 1))
        imports.setdefault(name.rsplit(".", 1)[-1], set()).add(name)
        if name.startswith(_LEGACY):
            simple = name[len(_LEGACY) :]
            if simple == "*":
                wildcard = True
            elif simple in _SUPPORTED:
                imported_legacy.add(simple)
            else:
                raise ValueError(f"Unsupported legacy annotation import: {name}")
            edits.append(
                (token.start, tokens[end].end, _comments(source[token.start : tokens[end].end]))
            )
    if imported_legacy or wildcard:
        for match in _LEX.finditer(source):
            text = match.group()
            if text == "\\" and re.match(r"u+[0-9a-fA-F]{4}", source[match.end() :]):
                raise ValueError("Unsupported Unicode escape in legacy annotation source code")
            if text.startswith(("//", "/*")) and re.search(
                r"\\u+(?:000[aAdD]|002[fF]|005[cC])", text
            ):
                raise ValueError("Unsupported structural Unicode escape in Java comment")
    declarations = {
        tokens[index + 1].text
        for index, token in enumerate(tokens[:-1])
        if token.text in {"class", "interface", "enum", "record"}
    }
    for name in imported_legacy | (_SUPPORTED if wildcard else set()):
        if name in declarations or any(ref != _LEGACY + name for ref in imports.get(name, set())):
            raise ValueError(f"Legacy annotation name collision or ambiguous import: {name}")
    used_targets: set[str] = set()
    converted_indices: set[int] = set()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.text != "@" or index + 1 == len(tokens):
            index += 1
            continue
        name, end = _qualified(tokens, index + 1)
        legacy = name.startswith(_LEGACY)
        if legacy:
            name = name[len(_LEGACY) :]
        elif name in imported_legacy or (
            wildcard and (name in _LEGACY_NAMES or name.startswith("Api"))
        ):
            legacy = True
        if not legacy:
            index = end
            continue
        if name not in _SUPPORTED:
            raise ValueError(f"Unsupported legacy annotation: {name}")
        parts, end = _arguments(tokens, end)
        replacement, targets = _convert(name, parts)
        if name == "ApiParam" and _is_request_body_parameter(
            tokens, index, end, imports, declarations
        ):
            # A Parameter annotation on a Spring request body puts its text on
            # the shared schema, losing operation-specific body documentation.
            # Keep Spring's RequestBody import by qualifying the OpenAPI type.
            replacement = replacement.replace(
                "@Parameter(", "@io.swagger.v3.oas.annotations.parameters.RequestBody(", 1
            )
            targets = set()
        used_targets.update(targets)
        stop = tokens[end - 1].end
        edits.append((token.start, stop, _comments(source[token.start : stop]) + replacement))
        converted_indices.update(range(index, end))
        index = end
    for index, token in enumerate(tokens):
        if index in import_indices or index in converted_indices:
            continue
        if token.text in imported_legacy or (
            wildcard and (token.text in _LEGACY_NAMES or token.text.startswith("Api"))
        ):
            raise ValueError(f"Unsupported remaining legacy annotation reference: {token.text}")
        if token.text == "io" and _qualified(tokens, index)[0].startswith(_LEGACY):
            raise ValueError("Unsupported remaining qualified legacy annotation reference")
    additions: list[str] = []
    for name in sorted(used_targets):
        target = _IMPORTS[name]
        existing = imports.get(name, set())
        if name in declarations or any(ref != target for ref in existing):
            raise ValueError(f"OpenAPI annotation name collision: {name}")
        if target not in existing:
            if any(
                token.text == name
                and index not in import_indices
                and index not in converted_indices
                for index, token in enumerate(tokens)
            ):
                raise ValueError(f"OpenAPI annotation name collision: {name}")
            additions.append(f"import {target};\n")
    if additions:
        position = first_import if first_import is not None else package_end
        prefix = "\n" if position == package_end and package_end else ""
        edits.append((position, position, prefix + "".join(additions)))
    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    return source
