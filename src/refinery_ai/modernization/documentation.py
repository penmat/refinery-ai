"""Plan the supported Maven MVC documentation transition once, with exact versions."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from refinery_ai.documentation_support import DocumentationPlan, SourceEdit, convert_source
from refinery_ai.migration_contracts import MigrationCapabilityError
from refinery_ai.migration_sources import validate_source_paths
from refinery_ai.models import Dependency
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import TransformationSpec
from refinery_ai.modernization.versions import VersionCandidateProvider
from refinery_ai.recipes.catalog import RecipeCatalogSession


def plan_documentation_upgrade(
    evidence: ProjectEvidence,
    target_boot: str,
    catalog: RecipeCatalogSession,
    versions: VersionCandidateProvider,
) -> TransformationSpec | None:
    del catalog
    validate_source_paths(evidence.snapshot.repository)
    dependencies = evidence.snapshot.dependencies
    uses_fox = any(d.group == "io.springfox" for d in dependencies)
    docs = [d for d in dependencies if d.group == "org.springdoc"]
    legacy = [d for d in docs if not d.artifact.startswith("springdoc-openapi-starter-")]

    def resolved_version(dependency: Dependency) -> str:
        pom = ET.parse(evidence.snapshot.repository / "pom.xml").getroot()
        value = dependency.version
        if not value:
            value = next(
                (
                    d.findtext("{*}version")
                    for d in pom.findall("./{*}dependencyManagement/{*}dependencies/{*}dependency")
                    if d.findtext("{*}groupId") == dependency.group
                    and d.findtext("{*}artifactId") == dependency.artifact
                ),
                None,
            )
        properties = {c.tag.rsplit("}", 1)[-1]: c.text for c in pom.findall("./{*}properties/*")}
        seen = set()
        while value and value.startswith("${") and value.endswith("}") and value not in seen:
            seen.add(value)
            value = properties.get(value[2:-1])
        return value or ""

    if not uses_fox and not legacy:
        if (
            docs
            and target_boot.startswith("3.")
            and any(
                d.artifact != "springdoc-openapi-starter-webmvc-ui"
                or not re.fullmatch(r"2\.8\.\d+", resolved_version(d))
                for d in docs
            )
        ):
            raise MigrationCapabilityError(
                "api-documentation",
                "Existing Springdoc 2 stack lacks verified target compatibility",
            )
        return None
    if not target_boot.startswith("3."):
        return None
    if not re.fullmatch(r"3\.5\.\d+", target_boot):
        raise MigrationCapabilityError(
            "api-documentation", "No verified documentation compatibility mapping for target Boot"
        )
    if evidence.snapshot.build_system.value != "maven" or evidence.snapshot.build_files != [
        Path("pom.xml")
    ]:
        raise ValueError("Documentation migration currently requires single-module Maven MVC")
    root = evidence.snapshot.repository
    pom = ET.parse(root / "pom.xml").getroot()
    if pom.findall(".//{*}modules") or pom.findall(".//{*}profiles"):
        raise ValueError("Ambiguous documentation module/profile ownership")
    if any("webflux" in d.artifact for d in dependencies):
        raise MigrationCapabilityError(
            "api-documentation", "WebFlux documentation migration is not supported"
        )
    if legacy and (uses_fox or any(d.artifact != "springdoc-openapi-ui" for d in legacy)):
        raise MigrationCapabilityError(
            "api-documentation", "Mixed or unsupported Springdoc dependencies"
        )
    direct = {
        (d.findtext("{*}groupId"), d.findtext("{*}artifactId"))
        for d in pom.findall("./{*}dependencies/{*}dependency")
    }
    relevant = [d for d in dependencies if d.group in {"io.springfox", "org.springdoc"}]
    if any((d.group, d.artifact) not in direct for d in relevant):
        raise ValueError("Documentation dependency requires an unambiguous direct owner")
    owner = next(
        (
            a
            for a in ("spring-boot-starter-parent", "spring-boot-dependencies")
            if evidence.owners.get("org.springframework.boot:" + a)
        ),
        None,
    )
    if owner is None:
        raise ValueError("Documentation transition requires a resolved Boot owner")
    from refinery_ai.documentation_ownership import validate_documentation_ownership

    validate_documentation_ownership(
        {
            str(path.relative_to(root)): path.read_text()
            for path in (root / "src/main/java").rglob("*.java")
            if not path.is_symlink()
        }
    )
    edits = []
    for path in sorted((root / "src/main/java").rglob("*.java")):
        if path.is_symlink():
            raise ValueError("Documentation migration does not follow source symlinks")
        before = path.read_text()
        if any(
            marker in before
            for marker in ("springfox.", "org.springdoc.", "io.swagger.annotations.")
        ):
            try:
                after = convert_source(before, version=2)
            except ValueError as error:
                raise MigrationCapabilityError(
                    "api-documentation", str(error), (path.relative_to(root).as_posix(),)
                ) from error
            if after != before:
                edits.append(
                    SourceEdit(
                        converter_version=2,
                        path=path.relative_to(root).as_posix(),
                        before=before,
                        after=after,
                    )
                )
    candidates = [
        c
        for c in versions.candidates("org.springdoc", "springdoc-openapi-starter-webmvc-ui")
        if re.fullmatch(r"2\.8\.\d+", c.version)
    ]
    if not candidates:
        raise ValueError("No exact compatible Springdoc 2.8 release is available")
    chosen = max(candidates, key=lambda c: int(c.version.split(".")[-1]))
    saved = DocumentationPlan(
        schema_version=2,
        stack="springfox" if uses_fox else "springdoc1",
        target_boot=target_boot,
        springdoc_version=chosen.version,
        provenance={
            **chosen.model_dump(mode="json"),
            "source_revalidation": "verified-prerequisites-v1",
        },
        sources=edits,
    )
    from refinery_ai.documentation_support import prepare_documentation_edits

    prepare_documentation_edits(root, saved.model_dump(mode="json"))
    return TransformationSpec(
        recipe="refinery.UpgradeSpringBoot",
        artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
        options={
            "groupId": "org.springframework.boot",
            "artifactId": owner,
            "newVersion": target_boot,
            "migrateJakarta": bool(
                evidence.snapshot.spring_boot_version
                and evidence.snapshot.spring_boot_version.startswith("2.")
            ),
        },
        documentation=saved.model_dump(mode="json"),
    )
