"""Security candidate queries; unknown compatibility remains explicit."""

import re
from typing import Any, Protocol

from refinery_ai.inspectors.dependencies.models import Vulnerability
from refinery_ai.modernization.versions import VersionCandidate, VersionCandidateProvider


class VulnerabilitySource(Protocol):
    def query(self, purls: list[str]) -> dict[str, list[Vulnerability]]: ...


def remediation_candidates(
    group: str,
    artifact: str,
    current: str,
    versions: VersionCandidateProvider,
    scanner: VulnerabilitySource,
) -> list[VersionCandidate]:
    # Numeric versions can be ordered without pretending Maven qualifiers are SemVer.
    # Other forms require explicit compatibility evidence and are left unresolved.
    if not re.fullmatch(r"\d+(\.\d+)+", current):
        return []
    current_parts = tuple(int(v) for v in current.split("."))
    candidates = [
        v
        for v in versions.candidates(group, artifact)
        if re.fullmatch(r"\d+(\.\d+)+", v.version)
        and tuple(int(n) for n in v.version.split(".")) > current_parts
    ]
    candidates.sort(key=lambda v: tuple(int(n) for n in v.version.split(".")))
    # Keep recent candidates in each release line, including major-only fixes.
    # A long history of vulnerable patches must not hide the available fixed release.
    lines: dict[str, list[VersionCandidate]] = {}
    for candidate in candidates:
        lines.setdefault(candidate.version.split(".")[0], []).append(candidate)
    candidates = [c for line in list(lines.values())[:10] for c in line[-20:]]
    purls = [f"pkg:maven/{group}/{artifact}@{v.version}" for v in candidates]
    findings = scanner.query(purls) if purls else {}
    return [
        v
        for p, v in zip(purls, candidates, strict=True)
        if p in findings and not any(not issue.withdrawn for issue in findings[p])
    ]


def owner_remediation(
    dependency: dict[str, object],
    owners: dict[str, dict[str, object]],
    versions: VersionCandidateProvider,
    scanner: VulnerabilitySource,
    selected: dict[str, str],
) -> tuple[str, VersionCandidate, str] | None:
    """Prove a declared BOM/direct owner's candidate POM removes a transitive advisory.

    Unresolved inheritance or mediated versions are not guessed. Fresh graph/OSV
    verification remains required after execution.
    """
    victim = (str(dependency["group"]), str(dependency["artifact"]))
    path = dependency.get("dependency_path", ())
    direct_owner = (
        ":".join(str(path[0]).split(":")[:2]) if isinstance(path, (list, tuple)) and path else None
    )
    for coordinate, owner in owners.items():
        current = owner.get("version")
        if not isinstance(current, str) or coordinate.startswith("org.springframework.boot:"):
            continue
        is_bom = owner.get("kind") == "bom"
        if not is_bom and (owner.get("kind") != "direct" or coordinate != direct_owner):
            continue
        group, artifact = coordinate.split(":", 1)
        current_versions = versions.managed_versions(
            group, artifact, current, include_direct=not is_bom
        )
        if current_versions.get(victim) != dependency.get("version"):
            continue
        for candidate in remediation_candidates(group, artifact, current, versions, scanner):
            if coordinate in selected and candidate.version != selected[coordinate]:
                continue
            candidate_versions = versions.managed_versions(
                group, artifact, candidate.version, include_direct=not is_bom
            )
            fixed = candidate_versions.get(victim)
            if not fixed or fixed == dependency.get("version"):
                continue
            purl = f"pkg:maven/{victim[0]}/{victim[1]}@{fixed}"
            checked = scanner.query([purl])
            if purl in checked and not any(not v.withdrawn for v in checked[purl]):
                return coordinate, candidate, fixed
    return None


# Boot parent properties are intentionally bounded; imported Boot BOM properties
# cannot be overridden by consumer properties and are not eligible here.
BOOT_FAMILIES = {
    "jackson-bom.version": (
        "com.fasterxml.jackson",
        "jackson-bom",
        "com.fasterxml.jackson.core",
        "jackson-databind",
    ),
    "log4j2.version": (
        "org.apache.logging.log4j",
        "log4j-bom",
        "org.apache.logging.log4j",
        "log4j-core",
    ),
    "tomcat.version": (
        "org.apache.tomcat.embed",
        "tomcat-embed-core",
        "org.apache.tomcat.embed",
        "tomcat-embed-core",
    ),
    "spring-framework.version": (
        "org.springframework",
        "spring-framework-bom",
        "org.springframework",
        "spring-core",
    ),
    "postgresql.version": ("org.postgresql", "postgresql", "org.postgresql", "postgresql"),
}


def boot_family_property(group: str) -> str | None:
    for prefix, prop in (
        ("com.fasterxml.jackson", "jackson-bom.version"),
        ("org.apache.logging.log4j", "log4j2.version"),
        ("org.apache.tomcat", "tomcat.version"),
        ("org.springframework", "spring-framework.version"),
        ("org.postgresql", "postgresql.version"),
    ):
        if group == prefix or (prefix != "org.springframework" and group.startswith(prefix + ".")):
            return prop
    return None


def boot_family_remediation(
    dependency: dict[str, Any],
    inventory: list[dict[str, Any]],
    owners: dict[str, dict[str, Any]],
    boot: str,
    versions: VersionCandidateProvider,
    scanner: VulnerabilitySource,
) -> tuple[str, VersionCandidate, dict[tuple[str, str], str]] | None:
    """Prove the current parent owns a whole present family and a property fixes it.

    Only unchanged major lines and unambiguous inherited management are supported.
    Query every present member, not merely the initially vulnerable artifact.
    """
    prop = boot_family_property(str(dependency["group"]))
    parent = owners.get("org.springframework.boot:spring-boot-starter-parent", {})
    if (
        not prop
        or parent.get("kind") != "parent"
        or parent.get("version") != boot
        or parent.get("module", ".") != "."
    ):
        return None
    members = [d for d in inventory if boot_family_property(str(d["group"])) == prop]
    if any(
        owners.get(f"{d['group']}:{d['artifact']}", {}).get("version")
        or owners.get(f"{d['group']}:{d['artifact']}", {}).get("property")
        or owners.get(f"{d['group']}:{d['artifact']}", {}).get("managed_override")
        or owners.get(f"{d['group']}:{d['artifact']}", {}).get("kind") == "ambiguous"
        for d in members
    ):
        return None
    group, artifact, anchor_group, anchor_artifact = BOOT_FAMILIES[prop]
    # Any imported BOM may shadow Boot management; matching versions do not prove ownership.
    if any(owner.get("kind") == "bom" for owner in owners.values()):
        return None
    current = versions.managed_versions(
        "org.springframework.boot", "spring-boot-dependencies", boot
    )
    if any(current.get((d["group"], d["artifact"])) != d["version"] for d in members):
        return None
    anchor = current.get((anchor_group, anchor_artifact))
    if not anchor:
        return None
    for candidate in remediation_candidates(group, artifact, anchor, versions, scanner):
        if candidate.version.split(".")[0] != anchor.split(".")[0]:
            continue
        resolved = versions.managed_versions(
            "org.springframework.boot",
            "spring-boot-dependencies",
            boot,
            property_overrides={prop: candidate.version},
        )
        if any(
            not re.fullmatch(r"\d+(\.\d+)+", str(d["version"]))
            or not re.fullmatch(r"\d+(\.\d+)+", resolved.get((d["group"], d["artifact"]), ""))
            or tuple(int(n) for n in resolved[(d["group"], d["artifact"])].split("."))
            < tuple(int(n) for n in str(d["version"]).split("."))
            or resolved[(d["group"], d["artifact"])].split(".")[0]
            != str(d["version"]).split(".")[0]
            for d in members
        ):
            continue
        victim_version = resolved[(dependency["group"], dependency["artifact"])]
        if victim_version == dependency["version"]:
            continue
        purls = [
            f"pkg:maven/{d['group']}/{d['artifact']}@{resolved[(d['group'], d['artifact'])]}"
            for d in members
        ]
        checked = scanner.query(purls)
        if all(p in checked and not any(not v.withdrawn for v in checked[p]) for p in purls):
            return prop, candidate, resolved
    return None
