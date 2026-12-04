"""Read the bounded set of Spring property sources used by Boot compatibility edits."""

from __future__ import annotations

import re
from pathlib import Path

import yaml  # type: ignore[import-untyped]


def property_key(name: str) -> str:
    """Compare relaxed names including dotted YAML keys and bracketed map entries."""
    return re.sub(r"[-_.\[\]]", "", name).lower()


def effective_properties(path: Path) -> dict[str, str | None]:
    """Reject ambiguous owners instead of guessing the active property-source precedence."""
    values: dict[str, str | None] = {}

    def add(name: str, value: str | None) -> None:
        key = property_key(name)
        if key in values or not key:
            raise ValueError("duplicate effective application property")
        excluded = ("springconfig", "springprofiles", "springcloudconfig", "springapplicationjson")
        if key.startswith(excluded):
            raise ValueError("external configuration or profile ownership requires manual review")
        values[key] = value

    text = path.read_text()
    if path.suffix == ".properties":
        for line in text.splitlines():
            line = line.lstrip(" \t\f")
            if not line or line[0] in "#!":
                continue
            match = re.fullmatch(r"([^ \t\f=:]+)[ \t\f]*(?:[=:][ \t\f]*)?(.*)", line)
            if not match or "\\" in match[1] or (len(line) - len(line.rstrip("\\"))) % 2:
                raise ValueError("escaped or continued application property declaration")
            add(match[1], match[2].strip())
        return values

    if path.suffix not in {".yml", ".yaml"}:
        raise ValueError("unrecognized application property source")
    tree = yaml.compose(text)
    if tree is None:
        return values
    seen: set[int] = set()

    def visit(node: yaml.Node, name: str) -> None:
        if id(node) in seen:
            raise ValueError("YAML aliases or recursive configuration")
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            keys: set[str] = set()
            for k, v in node.value:
                if not isinstance(k, yaml.ScalarNode) or k.value == "<<" or k.value in keys:
                    raise ValueError("ambiguous YAML configuration")
                keys.add(k.value)
                visit(v, name + "." + k.value if name else k.value)
        else:
            add(name, node.value if isinstance(node, yaml.ScalarNode) else None)

    visit(tree, "")
    return values


def application_sources(root: Path) -> dict[Path, dict[str, str | None]]:
    resources = root / "src/main/resources"
    results: dict[Path, dict[str, str | None]] = {}
    for path in resources.rglob("*"):
        if (
            not path.is_file()
            or path.suffix not in {".yml", ".yaml", ".properties", ".xml"}
            or not re.fullmatch(r"(?:application|bootstrap)(?:-.+)?", path.stem)
        ):
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("property source escapes repository")
        if path.stem.startswith("bootstrap"):
            raise ValueError("additional bootstrap configuration owner")
        results[path] = effective_properties(path)
    return results
