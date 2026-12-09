"""Source-derived repairs for a bounded subset of Spring MVC and JPA migrations."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from refinery_ai.documentation_java import code_only
from refinery_ai.migration_sources import source_paths
from refinery_ai.migrations.java_source import Annotation, JavaType, Member, Token, parse_type

_SPRING = "org.springframework.web.bind.annotation"
_UNSUPPORTED_JPA = {
    "Access",
    "EmbeddedId",
    "IdClass",
    "AttributeOverride",
    "AttributeOverrides",
    "AssociationOverride",
    "AssociationOverrides",
    "JoinColumns",
    "SecondaryTable",
}


def _annotations(
    unit: JavaType, annotations: tuple[Annotation, ...], name: str
) -> list[Annotation]:
    return [a for a in annotations if unit.jpa(a, name)]


def _fields(
    unit: JavaType, types: dict[str, JavaType], seen: frozenset[str] = frozenset()
) -> list[tuple[JavaType, Member]] | None:
    if unit.name in seen:
        return None
    if not any(unit.jpa(a, n) for a in unit.annotations for n in ("Entity", "MappedSuperclass")):
        return None
    if any(
        a.name.rsplit(".", 1)[-1] in _UNSUPPORTED_JPA
        for annotations in [unit.annotations, *(m.annotations for m in unit.members)]
        for a in annotations
    ):
        return None
    result = [(unit, m) for m in unit.members if m.field]
    # Property access and computed mappings need a real Java/JPA resolver.
    if any(
        not m.field
        and any(
            unit.jpa(a, n) for a in m.annotations for n in ("Id", "Column", "ManyToOne", "OneToOne")
        )
        for m in unit.members
    ):
        return None
    if unit.parent:
        parent = _type(unit, unit.parent, types)
        inherited = _fields(parent, types, seen | {unit.name}) if parent else None
        if inherited is None:
            return None
        result += inherited
    names = [m.field[1] for _, m in result if m.field]
    return result if len(names) == len(set(names)) else None


def _type(owner: JavaType, name: str, types: dict[str, JavaType]) -> JavaType | None:
    target = types.get(name)
    if target is None:
        return None
    explicit = {i for i in owner.imports if i.rsplit(".", 1)[-1] == name}
    if explicit:
        return target if explicit == {target.package + "." + name} else None
    if owner.package == target.package or target.package + ".*" in owner.imports:
        return target
    return None


def _identifier(unit: JavaType, types: dict[str, JavaType]) -> tuple[str, str] | None:
    fields = _fields(unit, types)
    if fields is None:
        return None
    ids = [(u, m) for u, m in fields if _annotations(u, m.annotations, "Id")]
    if len(ids) != 1:
        return None
    u, m = ids[0]
    assert m.field
    column = _annotations(u, m.annotations, "Column")
    if len(column) > 1:
        return None
    return m.field[1], (column[0].literal("name") if column else None) or m.field[1]


def _columns(unit: JavaType, types: dict[str, JavaType]) -> dict[str, str]:
    fields = _fields(unit, types)
    if fields is None:
        return {}
    candidates: dict[str, list[str]] = {}
    properties = {m.field[1] for _, m in fields if m.field}
    for owner, member in fields:
        assert member.field
        typename, name = member.field
        scalar = _annotations(owner, member.annotations, "Column")
        joins = _annotations(owner, member.annotations, "JoinColumn")
        if len(scalar) == 1 and not joins:
            column = scalar[0].literal("name")
            if column:
                candidates.setdefault(column, []).append(name)
        elif (
            len(joins) == 1
            and not scalar
            and any(owner.jpa(a, n) for a in member.annotations for n in ("ManyToOne", "OneToOne"))
        ):
            column = joins[0].literal("name")
            target = _type(owner, typename, types)
            identifier = _identifier(target, types) if target else None
            reference = joins[0].literal("referencedColumnName")
            if column and identifier and (reference is None or reference == identifier[1]):
                candidates.setdefault(column, []).append(name + "." + identifier[0])
            elif column:
                candidates.setdefault(column, []).extend(["", ""])
    return {k: v[0] for k, v in candidates.items() if len(v) == 1 and k not in properties}


def _query_edits(
    unit: JavaType, types: dict[str, JavaType], entities: dict[str, JavaType], diagnostic: str
) -> list[tuple[int, int, str]]:
    reported = set(re.findall(r"Could not interpret path expression '([\w]+)'", diagnostic))
    managers = {
        m.field[1]
        for m in unit.members
        if m.field
        and any(unit.owns(m.field[0], p) for p in ("javax.persistence", "jakarta.persistence"))
        and m.field[0].rsplit(".", 1)[-1] == "EntityManager"
    }
    edits = []
    for member in unit.members:
        body = member.body
        for i in range(len(body) - 4):
            name = body[i].text
            if name not in managers or [t.text for t in body[i + 1 : i + 4]] != [
                ".",
                "createQuery",
                "(",
            ]:
                continue
            if i and body[i - 1].text == "." and (i < 2 or body[i - 2].text != "this"):
                continue
            # A parameter/local with the same name makes unqualified receiver ownership unclear.
            if not (i >= 2 and body[i - 2].text == "this") and any(
                t.text == name for t in member.header
            ):
                continue
            if any(
                t.text == name and j + 1 < len(body) and body[j + 1].text == "="
                for j, t in enumerate(body)
            ):
                continue
            literal = body[i + 4]
            try:
                query = json.loads(literal.text)
            except ValueError:
                continue
            if not isinstance(query, str):
                continue
            match = re.fullmatch(
                r"(SELECT\s+\w+\s+|DELETE\s+)FROM\s+(\w+)\s+(\w+)\s+WHERE\s+(\w+)(\s*=\s*)([^()]*)",
                query,
                re.I,
            )
            if not match or match[4] not in reported:
                continue
            entity = entities.get(match[2])
            if not entity:
                continue
            mapped = _columns(entity, types).get(match[4])
            if not mapped:
                continue
            # Only a scalar equality predicate, not SQL fragments or additional clauses.
            if match[6] and not re.fullmatch(r":\w+|\?\d+|\d+", match[6].strip()):
                continue
            updated = query[: match.start(4)] + match[3] + "." + mapped + query[match.end(4) :]
            edits.append((literal.start, literal.end, json.dumps(updated)))
    return edits


def _spring(unit: JavaType, annotations: tuple[Annotation, ...], name: str) -> list[Annotation]:
    return [
        a for a in annotations if a.name.rsplit(".", 1)[-1] == name and unit.owns(a.name, _SPRING)
    ]


def _routes(
    units: dict[Path, JavaType], diagnostic: str, custom: bool
) -> dict[Path, list[tuple[int, int, str]]]:
    if custom:
        return {}
    reported = set(
        re.findall(
            r"No (?:mapping for|endpoint) (GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) "
            r"(/[^\s.]+/?)[.\s]?",
            diagnostic,
        )
    )
    # Candidates include already-present routes to avoid introducing duplicate handlers.
    candidates: dict[tuple[str, str], list[tuple[Path, Annotation, Token]]] = {}
    for path, unit in units.items():
        if not _spring(unit, unit.annotations, "RestController") and not any(
            a.name.rsplit(".", 1)[-1] == "Controller"
            and unit.owns(a.name, "org.springframework.stereotype")
            for a in unit.annotations
        ):
            continue
        prefixes = _spring(unit, unit.annotations, "RequestMapping")
        if len(prefixes) != 1:
            continue
        prefix = prefixes[0].literal() if prefixes[0].argument() else prefixes[0].literal("path")
        if prefix is None or any(c in prefix for c in "{}*?$"):
            continue
        for member in unit.members:
            mappings = [
                a
                for a in member.annotations
                if a.name.rsplit(".", 1)[-1]
                in {
                    "RequestMapping",
                    "GetMapping",
                    "PostMapping",
                    "PutMapping",
                    "PatchMapping",
                    "DeleteMapping",
                }
                and unit.owns(a.name, _SPRING)
            ]
            if len(mappings) != 1:
                continue
            ann = mappings[0]
            args = ann.argument() or ann.argument("path")
            suffix = ann.literal() if ann.argument() else ann.literal("path")
            if suffix is None or len(args) != 1 or any(c in suffix for c in "{}*?$"):
                continue
            short = ann.name.rsplit(".", 1)[-1]
            if short == "RequestMapping":
                verb = "".join(t.text for t in ann.argument("method"))
                if not re.fullmatch(
                    r"RequestMethod\.(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)", verb
                ) or not unit.owns("RequestMethod", _SPRING):
                    continue
                verb = verb.split(".")[1]
            else:
                verb = short.removesuffix("Mapping").upper()
            route = "/" + "/".join(p.strip("/") for p in (prefix, suffix) if p.strip("/"))
            candidates.setdefault((verb, route), []).append((path, ann, args[0]))
    edits: dict[Path, list[tuple[int, int, str]]] = {}
    for verb, request in reported:
        if not request.endswith("/"):
            continue
        matches = candidates.get((verb, request.rstrip("/")), [])
        if len(matches) != 1:
            continue
        path, ann, arg = matches[0]
        value = json.loads(arg.text)
        if value.endswith("/"):
            continue
        edits.setdefault(path, []).append(
            (arg.start, arg.end, "{" + arg.text + ", " + json.dumps(value + "/") + "}")
        )
    return edits


def repair_boot_semantics(repository: Path, diagnostic: str) -> tuple[str, ...]:
    if "Could not interpret path expression" not in diagnostic and not re.search(
        r"No (?:mapping for|endpoint) ", diagnostic
    ):
        return ()
    paths = source_paths(repository)
    sources = {
        p: p.read_text()
        for p in paths
        if p.suffix == ".java" and p.is_relative_to(repository / "src/main/java")
    }
    units = {p: u for p, s in sources.items() if (u := parse_type(s)) is not None}
    local: dict[str, set[str]] = {}
    for u in units.values():
        local.setdefault(u.package, set()).add(u.name)
    for u in units.values():
        u.local_types = local[u.package]
    counts = Counter(u.name for u in units.values())
    types = {u.name: u for u in units.values() if counts[u.name] == 1}
    entity_list = [
        (a.literal("name") or u.name, u)
        for u in types.values()
        for a in u.annotations
        if u.jpa(a, "Entity")
    ]
    names = Counter(name for name, _ in entity_list)
    entities = {name: u for name, u in entity_list if names[name] == 1}
    xml = any(
        p.name in ("orm.xml", "persistence.xml", "hibernate.cfg.xml")
        or p.name.endswith(".hbm.xml")
        or (p.suffix == ".xml" and re.search(rb"<(?:[\w.-]+:)?entity-mappings\b", p.read_bytes()))
        for p in paths
    )
    custom = any(
        re.search(
            r"\b(?:configurePathMatch|setUseTrailingSlashMatch|setPatternParser|PathMatchConfigurer)\b",
            code_only(s),
        )
        for s in sources.values()
    )
    edits = _routes(units, diagnostic, custom)
    if not xml:
        for path, unit in units.items():
            edits.setdefault(path, []).extend(_query_edits(unit, types, entities, diagnostic))
    results = []
    for path, changes in edits.items():
        if not changes:
            continue
        source = sources[path]
        for start, end, replacement in sorted(set(changes), reverse=True):
            source = source[:start] + replacement + source[end:]
        if source != sources[path]:
            path.write_text(source)
            results.append(
                "Preserved source-mapped Boot 3 behavior: " + str(path.relative_to(repository))
            )
    return tuple(results)
