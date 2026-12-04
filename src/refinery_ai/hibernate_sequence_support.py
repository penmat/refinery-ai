"""Keep the single sequence used by Flyway-backed Hibernate 5 numeric AUTO identifiers."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml  # type: ignore[import-untyped]

from refinery_ai.documentation_java import code_only, tokens
from refinery_ai.migration_contracts import MigrationCapabilityError
from refinery_ai.migration_sources import validate_source_paths
from refinery_ai.spring_property_sources import application_sources, property_key

_SETTING = "spring.jpa.properties.hibernate.id.db_structure_naming_strategy"
_SQL_TEXT = re.compile(r"--[^\n]*|/\*[\s\S]*?\*/|'(?:''|[^'])*'")
_LEGACY_DDL = re.compile(r"^\s*CREATE\s+SEQUENCE\s+hibernate_sequence\s*$", re.I)


def _unsupported(detail: str) -> MigrationCapabilityError:
    return MigrationCapabilityError(
        "hibernate-identifiers", f"Unsupported Hibernate sequence migration: {detail}"
    )


def _read(root: Path, path: Path) -> str:
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("input path escapes the repository")
    return path.read_text()


def _schema(root: Path, migrations: Path) -> str | None:
    files = sorted(migrations.glob("*.sql"))
    text = "\n".join(_read(root, path) for path in files)
    sql = _SQL_TEXT.sub(" ", text)
    if not re.search(r'\bcreate\s+sequence\s+"?hibernate_sequence\b', sql, re.I):
        return None
    statements = sql.split(";")
    sequences = [
        s for s in statements if re.search(r"\b(?:sequence|hibernate_sequence|nextval)\b", s, re.I)
    ]
    if (
        len(sequences) != 1
        or not _LEGACY_DDL.fullmatch(sequences[0])
        or any(not re.fullmatch(r"V[\d._]+__.+\.sql", f.name) for f in files)
        or any(f.is_dir() for f in migrations.iterdir())
        or re.search(
            r"\$\$|\$\{|\b(?:generated\s+always|auto_increment|bigserial|serial)\b", sql, re.I
        )
    ):
        raise _unsupported(
            "schema ownership or sequence allocation differs from a single default sequence"
        )
    return sql


def _check_entities(root: Path, ddl: str) -> None:
    entities: set[str] = set()
    java = root / "src/main/java"
    for path in java.rglob("*.java"):
        source = _read(root, path)
        masked = code_only(source)
        if re.search(r"@(?:[\w.]+\.)?PropertySources?\b", masked):
            raise _unsupported("additional Java configuration property source")
        if re.search(
            r"\b(?:SequenceGenerator|TableGenerator|GenericGenerator|IdentifierGenerator|MappedSuperclass|EmbeddedId|IdClass|HibernatePropertiesCustomizer)\b",
            masked,
        ):
            raise _unsupported("explicit or inherited identifier configuration")
        if not re.search(r"@\s*(?:[\w.]+\.)?Entity\b", masked):
            if re.search(r"@\s*(?:[\w.]+\.)?GeneratedValue\b", masked):
                raise _unsupported("identifier outside a directly mapped entity")
            continue
        java_tokens = tokens(source)
        compact = "".join(java_tokens)
        if (
            len(re.findall(r"@Entity\b", masked)) != 1
            or len(re.findall(r"@Id\b", masked)) != 1
            or len(re.findall(r"@GeneratedValue\b", masked)) != 1
            or not re.search(
                r"@ Id @ GeneratedValue \( strategy = GenerationType \. AUTO \) private "
                + r"(?:Long|long|Integer|int) [A-Za-z_$][\w$]* ;",
                " ".join(java_tokens),
            )
            or not re.search(
                r"import\s+(?:javax|jakarta)\.persistence\.(?:\*|GeneratedValue)\s*;", masked
            )
        ):
            raise _unsupported(
                "requires a numeric, implicitly named AUTO identifier on every entity"
            )
        table = re.search(r'@Table\(name="([A-Za-z_][\w]*)"\)', compact)
        if not table or not re.search(rf"\bCREATE\s+TABLE\s+{re.escape(table[1])}\s*\(", ddl, re.I):
            raise _unsupported("an entity table is not owned by the observed Flyway migrations")
        entities.add(table[1])
    if not entities:
        raise _unsupported("no directly mapped numeric AUTO identifiers")


def _mapping(node: yaml.Node) -> dict[str, yaml.Node]:
    if not isinstance(node, yaml.MappingNode) or node.flow_style:
        raise _unsupported("requires unambiguous block-style YAML mappings")
    result = {}
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.value in result or key.value == "<<":
            raise _unsupported("duplicate, merged or non-scalar configuration key")
        result[key.value] = value
    return result


def _properties(node: yaml.Node, prefix: str = "") -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in _mapping(node).items():
        name = prefix + key
        if isinstance(value, yaml.MappingNode):
            values = _properties(value, name + ".")
        elif isinstance(value, yaml.ScalarNode):
            values = {name: value.value}
        else:
            if name.startswith(("spring.jpa", "spring.flyway", "spring.config")):
                raise _unsupported("complex JPA or Flyway settings")
            continue
        if values.keys() & result.keys():
            raise _unsupported("duplicate effective property")
        result.update(values)
    return result


def _config(root: Path, resources: Path) -> dict[Path, str]:
    path = resources / "application.yml"
    if not path.is_file():
        raise _unsupported("missing base application.yml")
    base = _read(root, path)
    base_node = yaml.compose(base)
    if not isinstance(base_node, yaml.MappingNode):
        raise _unsupported("invalid base application configuration")
    default = _properties(base_node)
    if default.get("spring.jpa.hibernate.ddl-auto") != "validate":
        raise _unsupported("Hibernate must validate the existing Flyway schema")
    try:
        sources = application_sources(root)
    except ValueError as error:
        raise _unsupported(str(error)) from None
    for values in sources.values():
        for key, value in values.items():
            if key == property_key(_SETTING) and value == "single":
                continue
            if key.startswith(
                (
                    "springflyway",
                    "springliquibase",
                    "springjpapropertieshibernateid",
                    "springjpapropertieshibernatedefaultschema",
                )
            ) or (key == "springjpahibernateddlauto" and value != "validate"):
                raise _unsupported("conflicting schema, identifier or migration settings")
    if default.get(_SETTING) == "single":
        return {}
    spring = _mapping(base_node).get("spring")
    jpa = _mapping(spring).get("jpa") if spring is not None else None
    if not isinstance(jpa, yaml.MappingNode):
        raise _unsupported("requires a nested spring.jpa configuration")
    properties = _mapping(jpa).get("properties")
    parent = properties if properties is not None else jpa
    if not isinstance(parent, yaml.MappingNode) or not parent.value or parent.flow_style:
        raise _unsupported("cannot safely extend the existing JPA properties")
    first = parent.value[0][0].start_mark
    indent = " " * first.column
    insertion = (
        indent + "hibernate.id.db_structure_naming_strategy: single\n"
        if properties is not None
        else indent
        + "properties:\n"
        + indent
        + "  hibernate.id.db_structure_naming_strategy: single\n"
    )
    position = first.index - first.column
    updated = base[:position] + insertion + base[position:]
    parsed = yaml.compose(updated)
    if parsed is None or _properties(parsed) != {**default, _SETTING: "single"}:
        raise _unsupported("configuration edit changed another setting")
    return {path: updated}


def prepare_hibernate_sequence_edits(root: Path) -> dict[Path, str]:
    """Return edits, preserving the historical no-change result for non-applicable inputs."""
    return plan_hibernate_sequence_edits(root) or {}


def plan_hibernate_sequence_edits(root: Path) -> dict[Path, str] | None:
    """Return None for an unrecognized mapping, and possibly empty edits for a proven mapping."""
    validate_source_paths(root)
    pom = root / "pom.xml"
    if not pom.is_file():
        return None
    project = ET.fromstring(_read(root, pom))
    direct = {
        (d.findtext("{*}groupId"), d.findtext("{*}artifactId"))
        for d in project.findall("./{*}dependencies/{*}dependency")
    }
    if (
        not {
            ("org.flywaydb", "flyway-core"),
            ("org.springframework.boot", "spring-boot-starter-data-jpa"),
        }
        <= direct
    ):
        return None
    resources = root / "src/main/resources"
    ddl = _schema(root, resources / "db/migration")
    if ddl is None:
        return None
    if (
        project.findall(".//{*}profiles")
        or project.findall(".//{*}modules")
        or any(
            p.name in {"orm.xml", "persistence.xml", "hibernate.cfg.xml"}
            or p.name.endswith(".hbm.xml")
            for p in resources.rglob("*.xml")
        )
        or (root / "src/main/kotlin").exists()
        or (root / "src/main/java/db/migration").exists()
    ):
        raise _unsupported("multiple mapping or migration owners")
    _check_entities(root, ddl)
    try:
        return _config(root, resources)
    except yaml.YAMLError:
        raise _unsupported("invalid or multi-document application YAML") from None
