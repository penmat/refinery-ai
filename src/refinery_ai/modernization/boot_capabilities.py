"""Discover semantic migration obligations from library and source usage."""

import re

from refinery_ai.documentation_java import code_only
from refinery_ai.migration_contracts import MigrationCapabilityError, MigrationGap
from refinery_ai.migration_sources import source_paths
from refinery_ai.models import DiscoverySnapshot
from refinery_ai.modernization.companion_owners import CompanionOwners


def discover_boot_gaps(snapshot: DiscoverySnapshot, target_boot: str) -> list[MigrationGap]:
    if not target_boot.startswith("3."):
        return []
    root = snapshot.repository
    paths = source_paths(root)
    java = {path: code_only(path.read_text()) for path in paths if path.suffix == ".java"}
    observed = {(d.group, d.artifact) for d in snapshot.dependencies}
    gaps: list[MigrationGap] = []

    def gap(capability: str, reason: str, files: list[str]) -> None:
        gaps.append(MigrationGap(id=capability, capability=capability, reason=reason, files=files))

    if ("com.h2database", "h2") in observed:
        CompanionOwners(snapshot, {("com.h2database", "h2")}).version(
            ("com.h2database", "h2"), required=False
        )
        gap(
            "h2-schema",
            "H2 schema and datasource compatibility require independent verification; "
            "no keyword or stored database changes are inferred.",
            [
                str(p.relative_to(root))
                for p in paths
                if p.suffix in {".sql", ".yml", ".yaml", ".properties"}
            ]
            or ["pom.xml"],
        )
    policy_files = [
        str(p.relative_to(root))
        for p, text in java.items()
        if re.search(r"\b(?:cn\.dev33\.satoken|com\.github\.sardine|io\.milton)\b", text)
    ]
    if policy_files or any(
        group == "cn.dev33" and "sa-token" in artifact for group, artifact in observed
    ):
        gap(
            "webdav-policy",
            "Authentication and request-method policy must be preserved across "
            "the servlet-library transition; custom routes are not inferred.",
            policy_files or ["pom.xml"],
        )
    identifier_files = [
        str(p.relative_to(root))
        for p, text in java.items()
        if re.search(r"\b(?:GeneratedValue|SequenceGenerator|GenericGenerator)\b", text)
    ]
    if identifier_files and any(
        artifact in {"spring-boot-starter-data-jpa", "hibernate-core"} for _, artifact in observed
    ):
        from refinery_ai.hibernate_identity_support import standard_identity_files
        from refinery_ai.hibernate_sequence_support import plan_hibernate_sequence_edits

        try:
            supported = (
                bool(standard_identity_files(root))
                or plan_hibernate_sequence_edits(root) is not None
            )
        except MigrationCapabilityError as error:
            gap(error.capability, error.reason, identifier_files)
            supported = True
        if not supported:
            gap(
                "hibernate-identifiers",
                "Identifier generation has no verified schema mapping "
                "for the destination Hibernate version.",
                identifier_files,
            )
    oauth_files = [
        str(p.relative_to(root))
        for p, text in java.items()
        if "org.springframework.boot.autoconfigure.security.oauth2." in text
        or "org.springframework.security.oauth2.config.annotation." in text
    ]
    if (
        oauth_files
        or ("org.springframework.security.oauth.boot", "spring-security-oauth2-autoconfigure")
        in observed
    ):
        from refinery_ai.oauth2_support import prepare_oauth2_edits

        try:
            supported_oauth = bool(prepare_oauth2_edits(root))
        except MigrationCapabilityError as error:
            gap(error.capability, error.reason, oauth_files or ["pom.xml"])
            supported_oauth = True
        if not supported_oauth:
            gap(
                "oauth2-policy",
                "Legacy OAuth2 APIs have no supported directly owned client mapping.",
                oauth_files or ["pom.xml"],
            )
    return gaps
