"""Freeze framework companion replacements against the exact destination BOM."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import urlsplit

from refinery_ai.migration_contracts import MigrationCapabilityError, MigrationGap
from refinery_ai.models import DiscoverySnapshot
from refinery_ai.modernization.companion_owners import (
    CompanionOwners,
    coordinate,
    resolve_property,
)
from refinery_ai.modernization.models import exact_version
from refinery_ai.modernization.versions import VersionCandidateProvider

THYMELEAF_COMPANIONS = (
    ("org.thymeleaf", "thymeleaf-spring5", "thymeleaf-spring6", "thymeleafVersion"),
    (
        "org.thymeleaf.extras",
        "thymeleaf-extras-springsecurity5",
        "thymeleaf-extras-springsecurity6",
        "thymeleafSecurityVersion",
    ),
)


@dataclass(frozen=True)
class CompanionPlan:
    options: dict[str, str | bool]
    gaps: list[MigrationGap]


def companion_options(
    snapshot: DiscoverySnapshot, target_boot: str, versions: VersionCandidateProvider
) -> dict[str, str | bool]:
    """Compatibility interface for callers that require fully supported companions."""
    plan = plan_companions(snapshot, target_boot, versions)
    if plan.gaps:
        gap = plan.gaps[0]
        raise MigrationCapabilityError(gap.capability, gap.reason, tuple(gap.files))
    return plan.options


def plan_companions(
    snapshot: DiscoverySnapshot, target_boot: str, versions: VersionCandidateProvider
) -> CompanionPlan:
    """Retain independent proven work while accumulating semantic capability gaps."""
    if not target_boot.startswith("3."):
        return CompanionPlan({}, [])
    observed = {(d.group, d.artifact) for d in snapshot.dependencies}
    needed = [entry for entry in THYMELEAF_COMPANIONS if entry[:2] in observed]
    mybatis = ("org.mybatis.spring.boot", "mybatis-spring-boot-starter")
    keys = {entry[:2] for entry in needed} | ({mybatis} if mybatis in observed else set())
    owners = CompanionOwners(snapshot, keys) if keys else None
    for group, previous, replacement, _ in needed:
        if (group, replacement) in observed:
            raise ValueError("Conflicting companion generations are both declared")
        assert owners is not None
        owners.version((group, previous), required=False)
    managed = (
        versions.managed_versions(
            "org.springframework.boot", "spring-boot-dependencies", target_boot
        )
        if needed
        else {}
    )
    result: dict[str, str | bool] = {}
    for group, _, replacement, option in needed:
        version = managed.get((group, replacement))
        if not version:
            raise ValueError(f"No exact destination BOM version for {group}:{replacement}")
        result[option] = exact_version(version)
    gaps = []
    if mybatis in observed:
        assert owners is not None
        try:
            result.update(_mybatis_options(owners, target_boot, versions))
        except MigrationCapabilityError as error:
            gaps.append(error.to_gap())
    # Every independent rule still runs, including its ownership validation.
    result = _with_additional_options(snapshot, target_boot, versions, result)
    return CompanionPlan(result, gaps)


def _mybatis_options(
    owners: CompanionOwners, target_boot: str, versions: VersionCandidateProvider
) -> dict[str, str | bool]:
    mybatis = ("org.mybatis.spring.boot", "mybatis-spring-boot-starter")
    current = owners.version(mybatis)
    if not target_boot.startswith("3.5."):
        raise MigrationCapabilityError(
            "mybatis-api",
            "No verified MyBatis compatibility mapping for destination Boot",
            ("pom.xml",),
        )
    match = re.fullmatch(r"(2\.\d+|3\.0)\.(\d+)", current or "")
    if not match:
        raise MigrationCapabilityError(
            "mybatis-api",
            "No verified MyBatis compatibility mapping for source version",
            ("pom.xml",),
        )
    if match[1] == "3.0" and int(match[2]) >= 5:
        return {}
    # 3.0.5 establishes the Boot 3.5 baseline; never select a 4.x or prerelease.
    candidates = [
        c.version
        for c in versions.candidates(*mybatis)
        if re.fullmatch(r"3\.0\.\d+", c.version) and int(c.version.split(".")[-1]) >= 5
    ]
    if not candidates:
        raise ValueError("No exact Boot 3.5 compatible MyBatis starter available")
    return {"mybatisVersion": max(candidates, key=lambda v: int(v.split(".")[-1]))}


def _with_additional_options(
    snapshot: DiscoverySnapshot,
    target_boot: str,
    versions: VersionCandidateProvider,
    result: dict[str, str | bool],
) -> dict[str, str | bool]:
    observed = {(d.group, d.artifact) for d in snapshot.dependencies}
    jjwt = ("io.jsonwebtoken", "jjwt")
    if jjwt in observed:
        owners = CompanionOwners(snapshot, {jjwt})
        if owners.version(jjwt) == "0.9.1":
            legacy_jaxb = ("javax.xml.bind", "jaxb-api")
            if legacy_jaxb in observed:
                jaxb_owners = CompanionOwners(snapshot, {legacy_jaxb})
                if jaxb_owners.version(legacy_jaxb, required=False) not in {None, "2.3.1"}:
                    raise ValueError("Conflicting existing legacy JAXB version")
                for pom in jaxb_owners.poms.values():
                    for node in pom.findall(".//dependency"):
                        if coordinate(node) == legacy_jaxb and (
                            node.findtext("scope", "compile") not in {"compile", "runtime"}
                            or node.findtext("type", "jar") != "jar"
                            or node.find("classifier") is not None
                        ):
                            raise ValueError("Conflicting existing legacy JAXB scope or type")
            # Java 21 preparation relocates JAXB to Jakarta coordinates. Boot 3
            # then manages those at 4.x, removing the javax API required inside
            # this exact legacy JWT implementation. Keep both namespaces.
            if not any(
                candidate.version == "2.3.1"
                for candidate in versions.candidates("javax.xml.bind", "jaxb-api")
            ):
                raise ValueError("No verified legacy JAXB 2.3.1 companion available")
            result["legacyJaxbVersion"] = "2.3.1"
    if ("com.microsoft.azure", "azure-spring-boot-bom") in observed:
        _validate_unused_legacy_azure_bom(snapshot, target_boot, versions)
        result["removeLegacyAzureBom"] = True
    return result


def _validate_unused_legacy_azure_bom(
    snapshot: DiscoverySnapshot, target_boot: str, versions: VersionCandidateProvider
) -> None:
    """Remove only the observed import when destination Boot owns remaining consumers."""
    message = "Legacy Azure BOM needs explicit compatibility review"
    key = ("com.microsoft.azure", "azure-spring-boot-bom")
    try:
        owners = CompanionOwners(snapshot, {key})
        if owners.version(key) != "2.1.2":
            raise ValueError(message)
        imports = [
            node
            for root in owners.poms.values()
            for node in root.findall("./dependencyManagement/dependencies/dependency")
            if coordinate(node) == key
        ]
        if (
            len(imports) != 1
            or imports[0].findtext("scope") != "import"
            or imports[0].findtext("type") != "pom"
            or any(
                coordinate(node) == key
                for root in owners.poms.values()
                for node in root.findall("./dependencies/dependency")
            )
        ):
            raise ValueError(message)
        legacy = _flatten_legacy_bom(versions, *key, "2.1.2")
        destination = versions.managed_versions(
            "org.springframework.boot", "spring-boot-dependencies", target_boot
        )
        if not legacy or not destination:
            raise ValueError(message)
        for dependency in snapshot.dependencies:
            consumer = (dependency.group, dependency.artifact)
            if consumer == key:
                continue
            if any("${" in part for part in consumer):
                raise ValueError(message)
            if (
                consumer in legacy and not destination.get(consumer)
            ) or dependency.group.startswith(("com.azure", "com.microsoft.azure")):
                raise ValueError(message)
    except (ValueError, OSError, ET.ParseError) as error:
        raise ValueError(message) from error
    for source in snapshot.repository.rglob("*.java"):
        if {".git", ".refinery", "target", "build"}.intersection(
            source.relative_to(snapshot.repository).parts
        ):
            continue
        if source.is_symlink() or re.search(
            r"\bcom\.(?:microsoft\.azure|azure)\b", source.read_text()
        ):
            raise ValueError(message)


def _flatten_legacy_bom(
    versions: VersionCandidateProvider, group: str, artifact: str, version: str, depth: int = 0
) -> set[tuple[str, str]]:
    """Require every legacy managed coordinate, including imported BOMs, to resolve.

    The general version lookup intentionally tolerates partial metadata; deletion
    cannot. These old BOMs have no parent and use project.version in properties.
    """
    if depth > 3 or not all(
        re.fullmatch(r"[A-Za-z0-9_.-]+", v) and ".." not in v for v in (group, artifact)
    ):
        raise ValueError("Unknown Azure BOM metadata")
    exact_version(version)
    for repository in versions.repositories:
        parsed = urlsplit(repository)
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query:
            raise ValueError("Unknown Azure BOM repository")
        url = (
            f"{repository.rstrip('/')}/{group.replace('.', '/')}/{artifact}/"
            f"{version}/{artifact}-{version}.pom"
        )
        try:
            content = versions.fetch(url)
            if len(content) > 2_000_000:
                raise ValueError("Oversized Azure BOM")
            root = ET.fromstring(content)
            for node in root.iter():
                node.tag = node.tag.rsplit("}", 1)[-1]
            if (
                coordinate(root) != (group, artifact)
                or root.findtext("version") != version
                or root.find("parent") is not None
                or root.find("profiles") is not None
            ):
                raise ValueError("Unknown Azure BOM ownership")
            properties = {n.tag: (n.text or "").strip() for n in root.findall("./properties/*")}
            properties.update({"project.version": version, "pom.version": version})
            result: set[tuple[str, str]] = set()
            declarations = root.findall("./dependencyManagement/dependencies/dependency")
            if not declarations:
                raise ValueError("Empty Azure BOM")
            for node in declarations:
                managed_group, _ = resolve_property(node.findtext("groupId"), properties)
                managed_artifact, _ = resolve_property(node.findtext("artifactId"), properties)
                pin, _ = resolve_property(node.findtext("version"), properties)
                if not managed_group or not managed_artifact or not pin:
                    raise ValueError("Unresolved Azure BOM coordinate")
                exact_version(pin)
                if node.findtext("scope") == "import":
                    if node.findtext("type") != "pom":
                        raise ValueError("Unknown Azure BOM import")
                    result.update(
                        _flatten_legacy_bom(
                            versions, managed_group, managed_artifact, pin, depth + 1
                        )
                    )
                else:
                    result.add((managed_group, managed_artifact))
            return result
        except (OSError, ValueError, ET.ParseError):
            continue
    raise ValueError("Unknown Azure BOM metadata")
