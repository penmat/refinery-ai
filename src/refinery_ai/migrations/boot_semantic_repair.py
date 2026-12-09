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
    if column and column[0].argument("name") and column[0].literal("name") is None:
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
            if joins[0].argument("referencedColumnName") and reference is None:
                if column:
                    candidates.setdefault(column, []).extend(["", ""])
                continue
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
            if not (i >= 2 and body[i - 2].text == "this") and (
                any(t.text == name for t in member.header)
                or any(
                    t.text == name and (j + 1 == len(body) or body[j + 1].text != ".")
                    for j, t in enumerate(body)
                )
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
    # Consume the complete request token; a dot is part of a URL, not a delimiter.
    reported = set(
        re.findall(
            r"No mapping for (GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) (/[^\s\"'<>]+)(?=\s|$)",
            diagnostic,
        )
    )
    routes: list[tuple[str, str, Path, Token | None]] = []
    for path, unit in units.items():
        if not _spring(unit, unit.annotations, "RestController") and not any(
            a.name.rsplit(".", 1)[-1] == "Controller"
            and unit.owns(a.name, "org.springframework.stereotype")
            for a in unit.annotations
        ):
            continue
        prefixes = _spring(unit, unit.annotations, "RequestMapping")
        if len(prefixes) > 1:
            return {}
        prefix = ""
        if prefixes:
            ann = prefixes[0]
            args = ann.argument() or ann.argument("path")
            if args:
                value = ann.literal() if ann.argument() else ann.literal("path")
                if value is None or any(c in value for c in "{}*?$"):
                    return {}
                prefix = value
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
            if len(mappings) > 1:
                return {}
            if not mappings:
                continue
            ann = mappings[0]
            args = ann.argument() or ann.argument("path")
            suffix = (ann.literal() if ann.argument() else ann.literal("path")) if args else ""
            # Unknown/array declarations may own the proposed alias. Refuse the
            # project instead of silently ignoring them during collision detection.
            if suffix is None or "$" in suffix:
                return {}
            short = ann.name.rsplit(".", 1)[-1]
            verb = short.removesuffix("Mapping").upper()
            if short == "RequestMapping":
                expression = "".join(t.text for t in ann.argument("method"))
                if not expression:
                    verb = "*"
                elif re.fullmatch(
                    r"RequestMethod\.(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)", expression
                ) and unit.owns("RequestMethod", _SPRING):
                    verb = expression.split(".")[1]
                else:
                    return {}
            route = "/" + prefix.lstrip("/")
            if suffix:
                route = route.rstrip("/") + "/" + suffix.lstrip("/")
            routes.append((verb, route, path, args[0] if len(args) == 1 else None))
    edits: dict[Path, list[tuple[int, int, str]]] = {}
    for verb, request in reported:
        if not request.endswith("/"):
            continue
        matches = [(path, arg) for v, r, path, arg in routes if v == verb and r == request[:-1]]
        if len(matches) != 1:
            continue
        # Include method-only controllers and parameterized handlers in collision
        # detection, even though only literal single paths can be rewritten.
        conflict = False
        for v, route, _, _ in routes:
            pattern = re.sub(r"\\\{[^{}]+\\\}", "[^/]+", re.escape(route))
            pattern = pattern.replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
            if v in (verb, "*") and re.fullmatch(pattern, request):
                conflict = True
        if conflict:
            continue
        path, arg = matches[0]
        if arg is None:
            continue
        value = json.loads(arg.text)
        if value.endswith("/") or any(c in value for c in "*?{}$"):
            continue
        edits.setdefault(path, []).append(
            (arg.start, arg.end, "{" + arg.text + ", " + json.dumps(value + "/") + "}")
        )
    return edits


def _plain_deleted_type(unit: JavaType, types: dict[str, JavaType], identifier: str) -> bool:
    """Only basic, unversioned entities without removal side effects are supported."""
    if any(other.parent == unit.name for other in types.values()):
        return False
    seen = set()
    getter = "get" + identifier[0].upper() + identifier[1:]
    found_getter = False
    while unit.name not in seen:
        seen.add(unit.name)
        allowed = {"Entity", "MappedSuperclass", "Table"}
        if any(a.name.rsplit(".", 1)[-1] not in allowed for a in unit.annotations):
            return False
        for member in unit.members:
            if any(
                a.name.rsplit(".", 1)[-1]
                in {
                    "Version",
                    "PreRemove",
                    "PostRemove",
                    "PreUpdate",
                    "PostUpdate",
                    "PrePersist",
                    "PostPersist",
                    "PostLoad",
                    "ManyToOne",
                    "OneToOne",
                    "OneToMany",
                    "ManyToMany",
                    "ElementCollection",
                    "Embedded",
                    "EmbeddedId",
                    "Convert",
                    "Formula",
                }
                for a in member.annotations
            ):
                return False
            header = "".join(t.text for t in member.header)
            if getter + "()" in header and not found_getter:
                if "".join(t.text for t in member.body) not in (
                    "returnthis." + identifier + ";",
                    "return" + identifier + ";",
                ):
                    return False
                found_getter = True
        if not unit.parent:
            return found_getter
        parent = _type(unit, unit.parent, types)
        if parent is None:
            return False
        unit = parent
    return False


def _bulk_delete_edits(
    unit: JavaType, types: dict[str, JavaType], entities: dict[str, JavaType], diagnostic: str
) -> list[tuple[int, int, str]]:
    targets = set(re.findall(r"unsaved transient instance of '([\w.]+)'", diagnostic))
    if not targets:
        return []
    managers = {
        m.field[1]
        for m in unit.members
        if m.field
        and m.field[0] == "EntityManager"
        and any(unit.owns("EntityManager", p) for p in ("javax.persistence", "jakarta.persistence"))
    }
    edits = []
    for member in unit.members:
        header = " ".join(t.text for t in member.header)
        method = re.fullmatch(
            r"(?:public |protected |private )?void \w+ \( (\w+) (\w+) \)(?: throws [\w. ]+)?",
            header,
        )
        if not method or not member.body:
            continue
        typename, argument = method.groups()
        target = _type(unit, typename, types)
        if not target or target.package + "." + target.name not in targets:
            continue
        identity = _identifier(target, types)
        if not identity or not _plain_deleted_type(target, types, identity[0]):
            continue
        body = list(member.body)
        if any(
            t.text in {"return", "throw", "break", "continue", "try", "catch", "finally"}
            for t in body
        ):
            continue
        if any(
            t.text == argument and j + 1 < len(body) and body[j + 1].text == "="
            for j, t in enumerate(body)
        ):
            continue
        try:
            first_end = next(i for i, t in enumerate(body) if t.text == ";")
        except StopIteration:
            continue
        first = "".join(t.text for t in body[: first_end + 1])
        # This redundant remove is the first statement; the explicit bulk deletion
        # remains the final statement. Nothing is reordered across unknown effects.
        for manager in managers:
            for receiver in (manager, "this." + manager):
                expected = (
                    f"{receiver}.remove({receiver}.contains({argument})?{argument}:"
                    f"{receiver}.merge({argument}));"
                )
                if first != expected:
                    continue
                for i, t in enumerate(body):
                    if t.text != "createQuery" or i < 2 or i + 2 >= len(body):
                        continue
                    literal = body[i + 2]
                    try:
                        query = json.loads(literal.text)
                    except ValueError:
                        continue
                    if not isinstance(query, str):
                        continue
                    match = re.fullmatch(
                        r"DELETE\s+FROM\s+(\w+)\s+(\w+)\s+WHERE\s+(\w+(?:\.\w+)?)\s*=\s*",
                        query,
                        re.I,
                    )
                    if not match or entities.get(match[1]) is not target:
                        continue
                    if match[3] not in (identity[0], match[2] + "." + identity[0]):
                        continue
                    start = i - 2
                    if start >= 2 and body[start - 1].text == ".":
                        start -= 2
                    if start and body[start - 1].text not in (";", "}"):
                        continue
                    # Require the final deletion to be an unconditional top-level statement.
                    if sum((t.text == "{") - (t.text == "}") for t in body[:start]) != 0:
                        continue
                    call = "".join(x.text for x in body[start:])
                    # A single local ID copied from the verified getter is supported.
                    # Its value must not be reassigned, incremented or shadowed.
                    pattern = (
                        re.escape(receiver + ".createQuery(" + literal.text + "+")
                        + r"(\w+)\)\.executeUpdate\(\);"
                    )
                    tail = re.fullmatch(pattern, call)
                    if not tail:
                        continue
                    variable = tail[1]
                    getter = "get" + identity[0][0].upper() + identity[0][1:]
                    words = [t.text for t in body]
                    expected_rhs = [variable, "=", argument, ".", getter, "(", ")", ";"]
                    assignments = [
                        j
                        for j in range(first_end + 2, start)
                        if words[j : j + 8] == expected_rhs
                        and words[j - 1] in {"Integer", "Long", "Short", "int", "long", "short"}
                        and (j < 2 or words[j - 2] in {";", "}"})
                    ]
                    if len(assignments) != 1:
                        continue
                    # Work in tokens, so an ID name inside a string/other identifier
                    # cannot be mistaken for an assignment or a local declaration.
                    occurrences = [j for j, x in enumerate(body) if x.text == variable]
                    writes = [
                        j
                        for j in occurrences
                        if j + 1 < len(body)
                        and body[j + 1].text
                        in (
                            "=",
                            "+=",
                            "-=",
                            "*=",
                            "/=",
                            "%=",
                            "&=",
                            "|=",
                            "^=",
                            "<<=",
                            ">>=",
                            ">>>=",
                            "++",
                            "--",
                        )
                    ]
                    if len(writes) != 1 or any(
                        j and body[j - 1].text in ("++", "--") for j in occurrences
                    ):
                        continue
                    if any(
                        x.text == manager and j + 1 < len(body) and body[j + 1].text == "="
                        for j, x in enumerate(body)
                    ):
                        continue
                    edits.extend(
                        [
                            (body[0].start, body[first_end].end, ""),
                            (
                                body[-1].end,
                                body[-1].end,
                                f"\n        {receiver}.detach("
                                f"{receiver}.getReference({typename}.class, {variable}));",
                            ),
                        ]
                    )
    return edits


def plan_boot_semantic_repairs(repository: Path, diagnostic: str) -> dict[Path, str]:
    if (
        "Could not interpret path expression" not in diagnostic
        and "unsaved transient instance of" not in diagnostic
    ) and not re.search(r"No (?:mapping for|endpoint) ", diagnostic):
        return {}
    paths = source_paths(repository)
    sources = {
        p: p.read_text()
        for p in paths
        if p.suffix == ".java" and p.is_relative_to(repository / "src/main/java")
    }
    units = {p: u for p, s in sources.items() if (u := parse_type(s)) is not None}
    local: dict[str, set[str]] = {}
    for source in sources.values():
        masked = code_only(source)
        package = re.search(r"\bpackage\s+([\w.]+)\s*;", masked)
        declared_names = re.findall(r"\b(?:class|interface|enum|record)\s+(\w+)", masked)
        local.setdefault(package[1] if package else "", set()).update(declared_names)
    for u in units.values():
        u.local_types = local[u.package]
    counts = Counter(u.name for u in units.values())
    types = {u.name: u for u in units.values() if counts[u.name] == 1}
    entity_list = [
        (a.literal("name") or u.name, u)
        for u in types.values()
        for a in u.annotations
        if u.jpa(a, "Entity") and (not a.argument("name") or a.literal("name") is not None)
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
            r"\b(?:configurePathMatch|setUseTrailingSlashMatch|setPatternParser|PathMatchConfigurer|requestMatchers|antMatchers|mvcMatchers|securityMatcher|securityMatchers|AntPathRequestMatcher|MvcRequestMatcher|RegexRequestMatcher)\b",
            code_only(s),
        )
        for s in sources.values()
    )
    edits = _routes(units, diagnostic, custom)
    if not xml:
        for path, unit in units.items():
            edits.setdefault(path, []).extend(_query_edits(unit, types, entities, diagnostic))
            edits[path].extend(_bulk_delete_edits(unit, types, entities, diagnostic))
    results: dict[Path, str] = {}
    for path, changes in edits.items():
        if not changes:
            continue
        source = sources[path]
        for start, end, replacement in sorted(set(changes), reverse=True):
            source = source[:start] + replacement + source[end:]
        if source != sources[path]:
            results[path] = source
    return results


def repair_boot_semantics(repository: Path, diagnostic: str) -> tuple[str, ...]:
    edits = plan_boot_semantic_repairs(repository, diagnostic)
    for path, source in edits.items():
        path.write_text(source)
    return tuple(
        "Preserved source-mapped Boot 3 behavior: " + str(p.relative_to(repository)) for p in edits
    )
