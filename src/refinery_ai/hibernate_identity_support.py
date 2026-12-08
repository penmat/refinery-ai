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
    if first in shadowed:
        return ""
    explicit = [item for item in imports if item.rsplit(".", 1)[-1] == first]
    if explicit:
        return explicit[0] + ("." + rest if rest else "") if len(explicit) == 1 else ""
    candidates = [item[:-1] + name for item in imports if item.endswith(".*")]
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
    scopes: list[bool] = []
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
            if generated:
                ids = [name for name, _ in annotations if name in {p + "Id" for p in _JPA}]
                if len(generated) != 1 or len(ids) != 1 or not scopes or not scopes[-1]:
                    return None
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
                if not (field or getter) or declaration[0] not in _NUMERIC:
                    return None
                found += 1
            if word == "{":
                scopes.append(
                    "class" in header
                    and any(
                        name in {p + kind for p in _JPA for kind in ("Entity", "MappedSuperclass")}
                        for name, _ in annotations
                    )
                )
            elif word == "}":
                if not scopes:
                    return None
                scopes.pop()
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
        or p.suffix in {".kt", ".kts"}
        for p in paths
    ):
        return []
    for path in paths:
        if path.suffix == ".xml" and re.search(
            r"<(?:[\w.-]+:)?(?:entity-mappings|hibernate-mapping)\b", path.read_text()
        ):
            return []
        if path.suffix in {".properties", ".yml", ".yaml"} and re.search(
            r"mapping[-_.](?:resources|files)|identifier_generator_strategy_provider|"
            r"metadata_builder_contributor",
            path.read_text(),
        ):
            return []
    sources = {p: code_only(p.read_text()) for p in paths if p.suffix == ".java"}
    shadowed = {
        name
        for source in sources.values()
        for name in re.findall(r"\b(?:class|interface|enum|record)\s+(\w+)", source)
        if name in _NAMES
    }
    result = []
    for path, source in sources.items():
        if re.search(r"\b(?:" + "|".join(sorted(_CUSTOM)) + r")\b", source):
            return []
        count = _identity_declarations(source, shadowed)
        if count is None:
            return []
        if count:
            result.append(str(path.relative_to(root)))
    return result
