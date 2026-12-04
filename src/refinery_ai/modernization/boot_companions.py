"""Freeze framework companion replacements against the exact destination BOM."""

import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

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


def companion_options(
    snapshot: DiscoverySnapshot, target_boot: str, versions: VersionCandidateProvider
) -> dict[str, str | bool]:
    if not target_boot.startswith("3."):
        return {}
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
    if mybatis in observed:
        if not target_boot.startswith("3.5."):
            raise ValueError("No verified MyBatis compatibility mapping for destination Boot")
        assert owners is not None
        current = owners.version(mybatis)
        match = re.fullmatch(r"(2\.\d+|3\.0)\.(\d+)", current or "")
        if not match:
            raise ValueError("No verified MyBatis compatibility mapping for source version")
        if match[1] == "3.0" and int(match[2]) >= 5:
            return _with_additional_options(snapshot, target_boot, versions, result)
        # 3.0.5 establishes the Boot 3.5 baseline; never select a 4.x or prerelease.
        candidates = [
            c.version
            for c in versions.candidates(*mybatis)
            if re.fullmatch(r"3\.0\.\d+", c.version) and int(c.version.split(".")[-1]) >= 5
        ]
        if not candidates:
            raise ValueError("No exact Boot 3.5 compatible MyBatis starter available")
        result["mybatisVersion"] = max(candidates, key=lambda v: int(v.split(".")[-1]))
    return _with_additional_options(snapshot, target_boot, versions, result)


def _with_additional_options(
    snapshot: DiscoverySnapshot,
    target_boot: str,
    versions: VersionCandidateProvider,
    result: dict[str, str | bool],
) -> dict[str, str | bool]:
    from refinery_ai.legacy_drive_bootstrap_support import (
        CONTEXT,
        SERVICE,
        h2_owner,
        prepare_legacy_drive_bootstrap_edits,
    )

    if any((snapshot.repository / path).exists() for path in (SERVICE, CONTEXT)):
        prepare_legacy_drive_bootstrap_edits(snapshot.repository)
        if not target_boot.startswith("3.5."):
            raise ValueError("No verified legacy drive Boot destination")
        managed = versions.managed_versions(
            "org.springframework.boot", "spring-boot-dependencies", target_boot
        )
        pin = managed.get(("com.h2database", "h2"), "")
        if not re.fullmatch(r"2\.\d+\.\d+", pin):
            raise ValueError("No exact destination BOM H2 version")
        current, _ = h2_owner(snapshot.repository)
        if (
            current is not None
            and current not in {"1.4.197", "1.4.200"}
            and (
                not re.fullmatch(r"2\.\d+\.\d+", current)
                or tuple(map(int, current.split("."))) > tuple(map(int, pin.split(".")))
            )
        ):
            raise ValueError("Unverified or newer H2 version requires explicit review")
        result.update(h2Version=pin, preserveLegacyH2Keywords=True, deferLegacyDriveContext=True)
    from refinery_ai.legacy_webdav_support import CONFIG as WEB_DAV_CONFIG
    from refinery_ai.legacy_webdav_support import prepare_legacy_webdav_edits

    if (snapshot.repository / WEB_DAV_CONFIG).exists():
        prepare_legacy_webdav_edits(snapshot.repository)
        if not target_boot.startswith("3.5.") or not any(
            candidate.version == "1.46.0"
            for candidate in versions.candidates("cn.dev33", "sa-token-spring-boot3-starter")
        ):
            raise ValueError("No verified SaToken 1.46.0 / Boot 3.5 WebDAV mapping")
        result.update(saTokenVersion="1.46.0", preserveLegacyWebDavMethods=True)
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
