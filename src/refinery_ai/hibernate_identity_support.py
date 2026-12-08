"""Recognize ordinary JPA IDENTITY mappings for build/test-based verification.

This is a bounded declaration classifier, not a schema or runtime verifier.
Unknown ownership or generator configuration retains the independent-check path.
"""

import re
from pathlib import Path

from refinery_ai.documentation_java import code_only, tokens
from refinery_ai.migration_sources import source_paths

_JPA = ("javax.persistence.", "jakarta.persistence.")
_CUSTOM = {
    "SequenceGenerator",
    "TableGenerator",
    "GenericGenerator",
    "GenericGenerators",
    "IdGeneratorType",
    "UuidGenerator",
    "IdentifierGenerator",
    "EmbeddedId",
    "IdClass",
    "AttributeOverride",
    "AttributeOverrides",
    "Access",
}
_NAMES = {"Id", "GeneratedValue", "GenerationType", "Entity", "MappedSuperclass"}
_NUMERIC = {"Long", "Integer", "Short", "long", "int", "short"}


def _resolve(name: str, imports: set[str], shadowed: set[str]) -> str:
    if name.startswith(_JPA):
        return name
    first, _, rest = name.partition(".")
    explicit = [item for item in imports if item.rsplit(".", 1)[-1] == first]
    if explicit:
        return explicit[0] + ("." + rest if rest else "") if len(explicit) == 1 else ""
    if first in shadowed:
        return ""
    # These standard-library packages declare none of the JPA names we resolve.
    harmless = {"java.util.*", "java.time.*", "java.math.*", "java.lang.*"}
    candidates = [
        item[:-1] + name for item in imports if item.endswith(".*") and item not in harmless
    ]
    return candidates[0] if len(candidates) == 1 else ""


def _annotation(words: list[str], start: int) -> tuple[str, list[str], int]:
    end = start + 2
    name = words[start + 1]
    while end + 1 < len(words) and words[end] == ".":
        name += "." + words[end + 1]
        end += 2
    args: list[str] = []
    if end < len(words) and words[end] == "(":
        depth = 1
        end += 1
        while end < len(words) and depth:
            word = words[end]
            depth += (word == "(") - (word == ")")
            if depth:
                args.append(word)
            end += 1
        if depth:
            return "", [], len(words)
    return name, args, end


def _identity_declarations(source: str, shadowed: set[str]) -> int | None:
    imports = set(re.findall(r"\bimport\s+(?:static\s+)?([\w.*]+)\s*;", source))
    words = tokens(source)
    # None denotes an ordinary block; mapped class scopes count their own IDs.
    scopes: list[int | None] = []
    inherits: list[bool] = []
    annotations: list[tuple[str, list[str]]] = []
    header: list[str] = []
    found = 0
    index = 0
    while index < len(words):
        word = words[index]
        if word == "@" and index + 1 < len(words):
            name, args, index = _annotation(words, index)
            if not name or name.rsplit(".", 1)[-1] in _CUSTOM:
                return None
            annotations.append((_resolve(name, imports, shadowed), args))
            if name.rsplit(".", 1)[-1] == "GeneratedValue" and annotations[-1][0] not in {
                p + "GeneratedValue" for p in _JPA
            }:
                return None
            continue
        if word in {";", "{", "}"}:
            generated = [
                (name, args)
                for name, args in annotations
                if name in {prefix + "GeneratedValue" for prefix in _JPA}
            ]
            ids = [name for name, _ in annotations if name in {p + "Id" for p in _JPA}]
            if ids or generated:
                if (
                    len(generated) > 1
                    or len(ids) != 1
                    or not scopes
                    or scopes[-1] is None
                    or scopes[-1] != 0
                    or inherits[-1]
                ):
                    return None
                scopes[-1] = 1
                if generated:
                    name, args = generated[0]
                    strategy = _resolve("".join(args[2:]), imports, shadowed)
                    if (
                        args[:2] != ["strategy", "="]
                        or strategy != name.rsplit(".", 1)[0] + ".GenerationType.IDENTITY"
                    ):
                        return None
                declaration = [w for w in header if w not in {"public", "protected", "private"}]
                # Only a single numeric field or zero-argument getter. Initializers,
                # composite IDs and ambiguous/custom declarations are not inferred.
                if declaration[:3] == ["java", ".", "lang"] and declaration[3:4] == ["."]:
                    declaration = declaration[4:]
                field = len(declaration) == 2 and word == ";"
                getter = len(declaration) == 4 and declaration[2:] == ["(", ")"] and word == "{"
                allowed = _NUMERIC if generated else _NUMERIC | {"String"}
                if not (field or getter) or declaration[0] not in allowed:
                    return None
                found += bool(generated)
            if word == "{":
                mapped = "class" in header and any(
                    name in {p + kind for p in _JPA for kind in ("Entity", "MappedSuperclass")}
                    for name, _ in annotations
                )
                scopes.append(0 if mapped else None)
                # Inherited IDs are supported, but redeclaring an ID in a subclass
                # needs richer hierarchy analysis than this bounded classifier.
                inherits.append("extends" in header)
            elif word == "}":
                if not scopes:
                    return None
                scopes.pop()
                inherits.pop()
            header = []
            annotations = []
        else:
            header.append(word)
        index += 1
    return found if not scopes else None


def standard_identity_files(root: Path) -> list[str]:
    """Return declarations only if every observed generated ID is ordinary IDENTITY."""
    paths = source_paths(root)
    if any(
        p.name in {"orm.xml", "persistence.xml", "hibernate.cfg.xml"}
        or p.name.endswith(".hbm.xml")
        or p.suffix in {".kt", ".kts", ".groovy", ".scala"}
        for p in paths
    ):
        return []
    for path in paths:
        if path.suffix == ".xml" and re.search(
            rb"<(?:[\w.-]+:)?(?:entity-mappings|hibernate-mapping)\b", path.read_bytes()
        ):
            return []
        if path.suffix in {".properties", ".yml", ".yaml"} and re.search(
            rb"mapping[-_.]?(?:resources|files)|identifier_generator_strategy_provider|"
            rb"metadata_builder_contributor",
            path.read_bytes(),
            re.IGNORECASE,
        ):
            return []
    sources = {p: code_only(p.read_text()) for p in paths if p.suffix == ".java"}

    def package(source: str) -> str:
        match = re.search(r"\bpackage\s+([\w.]+)\s*;", source)
        return match[1] if match else ""

    shadowed: dict[str, set[str]] = {}
    for source in sources.values():
        names = set(re.findall(r"\b(?:class|interface|enum|record)\s+(\w+)", source))
        shadowed.setdefault(package(source), set()).update(names & _NAMES)
    result = []
    for path, source in sources.items():
        if re.search(r"\bsetMapping(?:Resources|Locations|Files)\s*\(", source):
            return []
        count = _identity_declarations(source, shadowed[package(source)])
        if count is None:
            return []
        if count:
            result.append(str(path.relative_to(root)))
    return result
