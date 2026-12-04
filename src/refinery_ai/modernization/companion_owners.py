"""Resolve bounded companion declarations without assuming profile activation."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from refinery_ai.models import DiscoverySnapshot

Coordinate = tuple[str, str]


def coordinate(node: ET.Element) -> Coordinate:
    return (node.findtext("groupId", "").strip(), node.findtext("artifactId", "").strip())


def resolve_property(value: str | None, properties: dict[str, str]) -> tuple[str | None, set[str]]:
    used: set[str] = set()
    while value and (match := re.fullmatch(r"\$\{([^}]+)\}", value.strip())):
        if match[1] in used:
            return None, used
        used.add(match[1])
        value = properties.get(match[1])
    return (value.strip() if value and "${" not in value else None), used


class CompanionOwners:
    """Read local reactor parent properties; reject only relevant ambiguous owners."""

    def __init__(self, snapshot: DiscoverySnapshot, keys: set[Coordinate]) -> None:
        self.root = snapshot.repository.resolve()
        self.poms: dict[Path, ET.Element] = {}
        for relative in snapshot.build_files:
            if relative.name != "pom.xml":
                continue
            path = self.root / relative
            if path.is_symlink() or not path.resolve().is_relative_to(self.root):
                raise ValueError("Unresolved companion POM ownership")
            try:
                root = ET.parse(path).getroot()
            except (OSError, ET.ParseError) as error:
                raise ValueError("Unresolved companion POM ownership") from error
            for node in root.iter():
                node.tag = node.tag.rsplit("}", 1)[-1]
            self.poms[path.resolve()] = root
        for root in self.poms.values():
            allowed = root.findall("./dependencies/dependency") + root.findall(
                "./dependencyManagement/dependencies/dependency"
            )
            for node in root.findall(".//dependency"):
                if coordinate(node) in keys and node not in allowed:
                    raise ValueError("Ambiguous companion profile or plugin declaration")
            for section in ("./dependencies", "./dependencyManagement/dependencies"):
                seen: set[Coordinate] = set()
                for node in root.findall(section + "/dependency"):
                    key = coordinate(node)
                    if key in keys and key in seen:
                        raise ValueError("Duplicate companion declaration")
                    seen.add(key)

    def chain(self, path: Path) -> list[ET.Element]:
        result: list[ET.Element] = []
        seen: set[Path] = set()
        while path in self.poms:
            if path in seen:
                raise ValueError("Cyclic companion parent ownership")
            seen.add(path)
            root = self.poms[path]
            result.append(root)
            parent = root.find("parent")
            if parent is None:
                break
            relative = parent.find("relativePath")
            if relative is not None and not (relative.text or "").strip():
                break
            candidate = (path.parent / (parent.findtext("relativePath") or "../pom.xml")).resolve()
            if candidate.is_dir():
                candidate /= "pom.xml"
            if candidate not in self.poms:
                break
            target = self.poms[candidate]
            group = target.findtext("groupId") or target.findtext("parent/groupId")
            version = target.findtext("version") or target.findtext("parent/version")
            if (group, target.findtext("artifactId"), version) != (
                parent.findtext("groupId"),
                parent.findtext("artifactId"),
                parent.findtext("version"),
            ):
                # Maven ignores a mismatched relative POM and resolves the remote
                # parent instead. Its properties remain unknown to this reader.
                break
            path = candidate
        return result

    def version(self, key: Coordinate, *, required: bool = True) -> str | None:
        values: set[str | None] = set()
        for path in self.poms:
            chain = self.chain(path)
            properties: dict[str, str] = {}
            for root in reversed(chain):
                properties.update(
                    {n.tag: (n.text or "").strip() for n in root.findall("./properties/*")}
                )
            managed = [
                n
                for root in chain
                for n in root.findall("./dependencyManagement/dependencies/dependency")
                if coordinate(n) == key
            ]
            declarations = [
                n
                for root in chain
                for n in root.findall("./dependencies/dependency")
                if coordinate(n) == key
            ] + managed
            for node in declarations:
                raw = node.findtext("version")
                if raw is None and managed:
                    raw = managed[0].findtext("version")
                value, used = resolve_property(raw, properties)
                for root in chain:
                    if any(n.tag in used for n in root.findall("./profiles/profile/properties/*")):
                        raise ValueError("Ambiguous companion profile property override")
                    for name in used:
                        if len([n for n in root.findall("./properties/*") if n.tag == name]) > 1:
                            raise ValueError("Duplicate companion version property")
                if value is None and (required or raw is not None):
                    raise ValueError("Unresolved companion version owner")
                values.add(value)
        if not values:
            raise ValueError("Missing companion declaration owner")
        if len(values) != 1:
            raise ValueError("Conflicting companion versions across declarations or modules")
        return values.pop()
