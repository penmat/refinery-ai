"""Bounded compatibility edits for the verified legacy Zfile drive bootstrap."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml  # type: ignore[import-untyped]

from refinery_ai.documentation_java import code_only, tokens
from refinery_ai.modernization.companion_owners import resolve_property
from refinery_ai.spring_property_sources import property_key

BASE = Path("src/main/java/im/zhaojun/zfile")
SERVICE = BASE / "service/DriveConfigService.java"
CONTEXT = BASE / "context/DriveContext.java"
CONFIG = Path("src/main/resources/application.yml")
URL = "jdbc:h2:${zfile.db.path}"
TARGET_URL = URL + ";NON_KEYWORDS=KEY,VALUE"
LAZY = "org.springframework.context.annotation.Lazy"
MANUAL_H2_LIMITATION = (
    "Existing H2 1.4 database files require a manual offline export with the old driver "
    "and import into a new H2 2 database before application startup. Back up and preserve "
    "the original files; Refinery does not open, convert or overwrite user databases."
)


def _unsupported(reason: str) -> ValueError:
    return ValueError(f"Unsupported legacy drive bootstrap: {reason}")


def _read(root: Path, relative: Path) -> str:
    path = root / relative
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise _unsupported(f"missing or unsafe source owner: {relative}")
    return path.read_text()


def _field(source: str, field_type: str, name: str) -> list[str]:
    java = tokens(source)
    matches = [
        i
        for i, value in enumerate(java)
        if value == name
        and java[max(0, i - 2) : i] == ["private", field_type]
        and java[i + 1 : i + 2] == [";"]
    ]
    if len(matches) != 1:
        raise _unsupported(f"ambiguous injection or entity field: {name}")
    end = matches[0] + 1
    start = end - 1
    while start >= 0 and java[start] not in {";", "{", "}"}:
        start -= 1
    declaration = java[start + 1 : end + 1]
    if declaration[-4:] != ["private", field_type, name, ";"]:
        raise _unsupported(f"unsupported field declaration: {name}")
    return declaration[:-4]


def _resource_owner(source: str) -> None:
    imports = re.findall(r"\bimport\s+([\w.]+\.Resource)\s*;", code_only(source))
    if len(imports) != 1 or imports[0] not in {
        "javax.annotation.Resource",
        "jakarta.annotation.Resource",
    }:
        raise _unsupported("Resource annotation owner is unresolved")


def _cycle(root: Path) -> dict[Path, str]:
    service, context = _read(root, SERVICE), _read(root, CONTEXT)
    for source, package, name in (
        (service, "service", "DriveConfigService"),
        (context, "context", "DriveContext"),
    ):
        compact = "".join(tokens(source))
        if (
            f"packageim.zhaojun.zfile.{package};" not in compact
            or len(re.findall(rf"\bclass\s+{name}\b", code_only(source))) != 1
        ):
            raise _unsupported("drive component type ownership differs")
        _resource_owner(source)
    if "importim.zhaojun.zfile.context.DriveContext;" not in "".join(tokens(service)):
        raise _unsupported("DriveContext field type is unresolved")
    if "importim.zhaojun.zfile.service.DriveConfigService;" not in "".join(tokens(context)):
        raise _unsupported("DriveConfigService field type is unresolved")
    if _field(context, "DriveConfigService", "driveConfigService") != ["@", "Resource"]:
        raise _unsupported("reverse injection edge differs")
    compact = "".join(tokens(context))
    if not all(
        s in compact
        for s in (
            "classDriveContextimplementsApplicationContextAware",
            "publicvoidsetApplicationContext(ApplicationContextapplicationContext)throwsBeansException{",
            "List<DriveConfig>list=driveConfigService.list();",
        )
    ):
        raise _unsupported("drive initialization callback differs")
    annotations = _field(service, "DriveContext", "driveContext")
    if annotations == ["@", "Resource", "@", *LAZY.replace(".", " . ").split()]:
        return {}
    if annotations != ["@", "Resource"]:
        raise _unsupported("service injection annotations differ")
    updated, count = re.subn(
        r"(?m)^([ \t]*)(private\s+DriveContext\s+driveContext\s*;)",
        rf"\1@{LAZY}\n\1\2",
        service,
    )
    if count != 1:
        raise _unsupported("cannot locate the unique drive field source span")
    return {root / SERVICE: updated}


def _entity_owners(root: Path) -> None:
    for name, table, value_annotations in (
        ("SystemConfig", "SYSTEM_CONFIG", ["@", "Lob"]),
        ("StorageConfig", "STORAGE_CONFIG", ["@", "Lob"]),
    ):
        source = _read(root, BASE / f"model/entity/{name}.java")
        compact = "".join(tokens(source))
        for annotation in ("Entity", "Column", "Lob"):
            imports = re.findall(rf"\bimport\s+([\w.]+\.{annotation})\s*;", code_only(source))
            if len(imports) != 1 or imports[0] not in {
                f"javax.persistence.{annotation}",
                f"jakarta.persistence.{annotation}",
            }:
                raise _unsupported("entity annotation owner differs")
        if len(re.findall(rf"\bclass\s+{name}\b", code_only(source))) != 1:
            raise _unsupported("entity class owner differs")
        if (
            f'@Entity(name="{table}")' not in compact
            or "packageim.zhaojun.zfile.model.entity;" not in compact
        ):
            raise _unsupported("reserved identifier entity ownership differs")
        if (
            _field(source, "String", "key") != ["@", "Column", "(", "name", "=", '"k"', ")"]
            or _field(source, "String", "value") != value_annotations
        ):
            raise _unsupported("reserved identifier mappings differ")


def _configuration(root: Path) -> dict[Path, str]:
    resources = root / "src/main/resources"
    sources = [
        p.relative_to(root)
        for p in resources.rglob("*")
        if p.is_file()
        and p.suffix in {".yml", ".yaml", ".properties", ".xml"}
        and re.fullmatch(r"(?:application|bootstrap)(?:-.+)?", p.stem)
    ]
    if sources != [CONFIG]:
        raise _unsupported("additional application/profile configuration owner")
    text = _read(root, CONFIG)
    try:
        tree = yaml.compose(text)
    except yaml.YAMLError as error:
        raise _unsupported("invalid or multi-document YAML") from error
    values: dict[str, yaml.ScalarNode] = {}
    seen: set[int] = set()

    def visit(node: yaml.Node, prefix: str = "") -> None:
        if id(node) in seen:
            raise _unsupported("YAML aliases or recursive configuration")
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            if node.flow_style:
                raise _unsupported("requires observed block-style YAML")
            keys = set()
            for key, value in node.value:
                if not isinstance(key, yaml.ScalarNode) or key.value == "<<" or key.value in keys:
                    raise _unsupported("duplicate or merged YAML key")
                keys.add(key.value)
                visit(value, prefix + "." + key.value if prefix else key.value)
        elif isinstance(node, yaml.ScalarNode):
            key = property_key(prefix)
            if key in values:
                raise _unsupported("duplicate effective configuration property")
            values[key] = node
        else:
            raise _unsupported("complex application configuration owner")

    if tree is None:
        raise _unsupported("missing application configuration")
    visit(tree)
    for key, node in values.items():
        if key.startswith(
            ("springconfig", "springprofiles", "springcloudconfig", "springapplicationjson")
        ) and (key != "springprofilesactive" or node.value != "prod"):
            raise _unsupported("external or dynamic profile configuration owner")
        if (
            key.startswith("springdatasource")
            and key
            not in {
                "springdatasourcedriverclassname",
                "springdatasourceurl",
                "springdatasourceusername",
                "springdatasourcepassword",
            }
        ) or key.startswith("springjpapropertieshibernateconnection"):
            raise _unsupported("additional datasource URL owner")
    required = {
        "springdatasourcedriverclassname": "org.h2.Driver",
        "springjpahibernateddlauto": "update",
        "springprofilesactive": "prod",
    }
    if any(values.get(k) is None or values[k].value != v for k, v in required.items()):
        raise _unsupported("H2/JPA configuration shape differs")
    url = values.get("springdatasourceurl")
    if url is None or url.style is not None or url.value not in {URL, TARGET_URL}:
        raise _unsupported("H2 URL owner differs")
    if url.value == TARGET_URL:
        return {}
    updated = text[: url.start_mark.index] + TARGET_URL + text[url.end_mark.index :]
    if yaml.safe_load(updated) == yaml.safe_load(text):
        raise _unsupported("H2 URL edit was not applied")
    return {root / CONFIG: updated}


def h2_owner(root: Path) -> tuple[str | None, str | None]:
    project = ET.fromstring(_read(root, Path("pom.xml")))
    if project.findall(".//{*}profiles") or project.findall(".//{*}modules"):
        raise _unsupported("multiple Maven/profile owners")
    property_nodes = project.findall("./{*}properties/*")
    if len({p.tag for p in property_nodes}) != len(property_nodes):
        raise _unsupported("duplicate Maven version property owner")
    properties = {
        p.tag.rsplit("}", 1)[-1]: (p.text or "").strip()
        for p in project.findall("./{*}properties/*")
    }
    dependencies = project.findall(".//{*}dependencies/{*}dependency")
    matches = []
    for dependency in dependencies:
        group, _ = resolve_property(dependency.findtext("{*}groupId"), properties)
        artifact, _ = resolve_property(dependency.findtext("{*}artifactId"), properties)
        scope, _ = resolve_property(dependency.findtext("{*}scope", "compile"), properties)
        if not group or not artifact or not scope:
            raise _unsupported("unresolved dependency management owner may override H2")
        if scope == "import":
            raise _unsupported("imported dependency management may override H2")
        if (group, artifact) == ("com.h2database", "h2"):
            matches.append(dependency)
    direct = project.findall("./{*}dependencies/{*}dependency")
    if (
        len(matches) != 1
        or matches[0] not in direct
        or matches[0].findtext("{*}scope", "compile") != "runtime"
        or matches[0].findtext("{*}type", "jar") != "jar"
        or matches[0].find("{*}classifier") is not None
        or len({node.tag for node in matches[0]}) != len(matches[0])
    ):
        raise _unsupported("ambiguous H2 dependency owner")
    if not any(
        (d.findtext("{*}groupId"), d.findtext("{*}artifactId"))
        == ("org.springframework.boot", "spring-boot-starter-data-jpa")
        for d in direct
    ):
        raise _unsupported("JPA dependency owner differs")
    raw = matches[0].findtext("{*}version")
    current, used = resolve_property(raw, properties)
    if (raw is not None and current is None) or (
        "h2.version" in properties and "h2.version" not in used
    ):
        raise _unsupported("unresolved or implicit H2 version override")
    parent = project.find("{*}parent")
    if parent is None or (parent.findtext("{*}groupId"), parent.findtext("{*}artifactId")) != (
        "org.springframework.boot",
        "spring-boot-starter-parent",
    ):
        raise _unsupported("Boot parent owner differs")
    boot, _ = resolve_property(parent.findtext("{*}version"), properties)
    return current, boot


def prepare_legacy_drive_bootstrap_edits(
    root: Path,
    *,
    after_rewrite: bool = False,
    h2_version: str | None = None,
    boot_version: str | None = None,
) -> dict[Path, str]:
    if not any((root / p).exists() for p in (SERVICE, CONTEXT)):
        return {}
    current, boot = h2_owner(root)
    if after_rewrite and (
        h2_version is None
        or re.fullmatch(r"2\.\d+\.\d+", h2_version) is None
        or boot != boot_version
        or current not in {None, h2_version}
    ):
        raise _unsupported("H2 destination did not resolve after dependency rewrite")
    for path in (root / "src/main/java").rglob("*.java"):
        source = _read(root, path.relative_to(root))
        masked = code_only(source)
        if re.search(r"@(?:[\w.]+\.)?PropertySources?\b", masked) or (
            "DataSource" in masked and re.search(r"@(?:[\w.]+\.)?Bean\b", masked)
        ):
            raise _unsupported("additional Java datasource/property owner")
    _entity_owners(root)
    changes = _cycle(root)
    changes.update(_configuration(root))
    return changes
