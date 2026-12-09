"""Bounded Java declaration views for source-preserving migration edits.

This is not a Java type checker. Unsupported/nested type declarations are omitted;
callers must establish library ownership before interpreting annotations or calls.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from refinery_ai.documentation_java import LEX, code_only


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


def lex(source: str) -> list[Token]:
    return [
        Token(m[0], m.start(), m.end())
        for m in LEX.finditer(source)
        if not m[0].startswith(("//", "/*"))
    ]


def closing(items: list[Token], start: int) -> int:
    opening = items[start].text
    ending = {"(": ")", "{": "}", "[": "]"}[opening]
    depth = 0
    for index in range(start, len(items)):
        if items[index].text == opening:
            depth += 1
        if items[index].text == ending:
            depth -= 1
        if depth == 0:
            return index
    raise ValueError("Unbalanced Java declaration")


@dataclass(frozen=True)
class Annotation:
    name: str
    args: tuple[Token, ...]
    start: int
    end: int

    def argument(self, key: str = "value") -> tuple[Token, ...]:
        groups: list[list[Token]] = [[]]
        depth = 0
        for item in self.args:
            if item.text in ("(", "{", "["):
                depth += 1
            if item.text in (")", "}", "]"):
                depth -= 1
            if item.text == "," and depth == 0:
                groups.append([])
            else:
                groups[-1].append(item)
        matches = []
        for group in groups:
            if len(group) >= 2 and group[1].text == "=":
                if group[0].text == key:
                    matches.append(tuple(group[2:]))
            elif key == "value" and group:
                matches.append(tuple(group))
        return matches[0] if len(matches) == 1 else ()

    def literal(self, key: str = "value") -> str | None:
        args = self.argument(key)
        if len(args) != 1 or not args[0].text.startswith('"'):
            return None
        try:
            value = json.loads(args[0].text)
            return value if isinstance(value, str) else None
        except ValueError:
            return None


def annotation(items: list[Token], start: int) -> tuple[Annotation, int]:
    index = start + 2
    name = items[start + 1].text
    while index + 1 < len(items) and items[index].text == ".":
        name += "." + items[index + 1].text
        index += 2
    args: tuple[Token, ...] = ()
    if index < len(items) and items[index].text == "(":
        end = closing(items, index)
        args = tuple(items[index + 1 : end])
        index = end + 1
    return Annotation(name, args, items[start].start, items[index - 1].end), index


@dataclass(frozen=True)
class Member:
    annotations: tuple[Annotation, ...]
    header: tuple[Token, ...]
    body: tuple[Token, ...]
    start: int
    end: int

    @property
    def field(self) -> tuple[str, str] | None:
        words = [
            t.text
            for t in self.header
            if t.text
            not in ("private", "public", "protected", "final", "static", "transient", "volatile")
        ]
        if len(words) == 2 and not self.body and all(re.fullmatch(r"[\w$]+", w) for w in words):
            return words[0], words[1]
        return None


@dataclass
class JavaType:
    name: str
    parent: str | None
    package: str
    imports: set[str]
    annotations: tuple[Annotation, ...]
    members: list[Member]
    local_types: set[str] = field(default_factory=set)

    def owns(self, name: str, package: str) -> bool:
        target = package + "." + name.rsplit(".", 1)[-1]
        if "." in name:
            return name == target
        explicit = {i for i in self.imports if i.rsplit(".", 1)[-1] == name}
        if explicit:
            return explicit == {target}
        if name in self.local_types:
            return False
        wildcards = {i for i in self.imports if i.endswith(".*") and not i.startswith("java.")}
        return wildcards == {package + ".*"}

    def jpa(self, annotation: Annotation, name: str) -> bool:
        return annotation.name.rsplit(".", 1)[-1] == name and any(
            self.owns(annotation.name, p) for p in ("javax.persistence", "jakarta.persistence")
        )


def parse_type(source: str) -> JavaType | None:
    items = lex(source)
    classes = [
        i
        for i, t in enumerate(items)
        if t.text in ("class", "interface", "enum", "record")
        and (not i or items[i - 1].text != ".")
    ]
    if len(classes) != 1 or items[classes[0]].text != "class":
        return None
    position = classes[0]
    try:
        opening = next(i for i in range(position, len(items)) if items[i].text == "{")
        end = closing(items, opening)
        header = [t.text for t in items[position + 2 : opening]]
        parent = None
        if header[:1] == ["extends"]:
            if len(header) < 2:
                return None
            parent = header[1]
            header = header[2:]
        if header and header[0] != "implements":
            return None
        annotations = []
        index = 0
        while index < position:
            if items[index].text == "@":
                ann, index = annotation(items, index)
                annotations.append(ann)
            else:
                index += 1
        members = []
        index = opening + 1
        while index < end:
            start = index
            anns = []
            while index < end and items[index].text == "@":
                ann, index = annotation(items, index)
                anns.append(ann)
            header_tokens: list[Token] = []
            while index < end and items[index].text not in (";", "{"):
                if items[index].text == "@":
                    ann, index = annotation(items, index)
                    anns.append(ann)
                    continue
                if items[index].text == "(":
                    last = closing(items, index)
                    header_tokens.extend(items[index : last + 1])
                    index = last + 1
                    continue
                header_tokens.append(items[index])
                index += 1
            if index == end:
                return None
            body: tuple[Token, ...] = ()
            stop = index
            if items[index].text == "{":
                stop = closing(items, index)
                body = tuple(items[index + 1 : stop])
            members.append(
                Member(tuple(anns), tuple(header_tokens), body, items[start].start, items[stop].end)
            )
            index = stop + 1
        package = re.search(r"\bpackage\s+([\w.]+)\s*;", code_only(source))
        imports = set(re.findall(r"\bimport\s+([\w.*]+)\s*;", code_only(source)))
        return JavaType(
            items[position + 1].text,
            parent,
            package[1] if package else "",
            imports,
            tuple(annotations),
            members,
        )
    except (ValueError, IndexError, StopIteration):
        return None
