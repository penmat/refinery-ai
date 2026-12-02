"""Verified intermediate compatibility work before a full Java upgrade."""

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any

from refinery_ai.modernization.compatibility import CompatibilityProvider
from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import (
    CompletionPredicate,
    ModernizationObjective,
    TransformationSpec,
)


def project_coordinates(evidence: ProjectEvidence) -> set[tuple[str, str]]:
    coordinates = {(d.group, d.artifact) for d in evidence.snapshot.dependencies}
    coordinates.update(
        (d["group"], d["artifact"])
        for d in evidence.inventory
        if d.get("group") and d.get("artifact")
    )
    for file in evidence.snapshot.build_files:
        if file.name != "pom.xml":
            continue
        root = ET.parse(evidence.snapshot.repository / file).getroot()
        for plugin in root.findall(".//{*}plugin"):
            group = plugin.findtext("{*}groupId", "org.apache.maven.plugins")
            artifact = plugin.findtext("{*}artifactId")
            if group and artifact and "${" not in group + artifact:
                coordinates.add((group, artifact))
    return coordinates


def java_prerequisites(
    evidence: ProjectEvidence,
    target_java: int,
    selected_boot: str | None,
    lock: dict[str, Any],
    make_step: Callable[[str, dict[str, str | int | bool]], TransformationSpec],
) -> list[ModernizationObjective]:
    from refinery_ai.modernization.resolver import java_major

    result = []
    from refinery_ai.recipes.locking import LockedRecipe, tooling_prerequisite

    tooling = tooling_prerequisite(LockedRecipe.model_validate(lock))
    if tooling is not None:
        step = make_step("refinery.PrepareJavaTooling", {})
        step.recipe_lock = tooling.model_dump(mode="json")
        result.append(
            ModernizationObjective(
                id="java-tooling",
                category="compatibility",
                required=True,
                rationale="Prepare pinned Maven tooling before compiling newer Java bytecode",
                evidence_ids=["discovery"],
                transformations=[step],
                completion=CompletionPredicate(kind="receipt", no_change_proves_satisfied=True),
            )
        )
    current = evidence.snapshot.spring_boot_version
    observed_versions = {
        v.get("spring_boot") for v in evidence.module_versions.values() if v.get("spring_boot")
    }
    if len(observed_versions | ({current} if current else set())) > 1:
        raise ValueError("Mixed framework versions require per-module prerequisite planning")
    compatibility = CompatibilityProvider()
    if current and not compatibility.supports(current, target_java):

        def numeric(value: str) -> tuple[int, ...]:
            # Older Spring Boot stable releases use this suffix. Other qualifiers
            # remain unorderable here; do not treat RC/milestone builds as releases.
            value = value.removesuffix(".RELEASE")
            if not re.fullmatch(r"\d+(\.\d+)*", value):
                raise ValueError(
                    "Cannot establish framework prerequisite order for a qualified version"
                )
            return tuple(int(v) for v in value.split("."))

        source_levels = [
            java_major(v.get("java")) or java_major(evidence.snapshot.java_version)
            for v in evidence.module_versions.values()
        ]
        if not source_levels or any(v is None for v in source_levels):
            raise ValueError(
                "Cannot select a framework bridge without a discovered Java source level"
            )
        candidates = [
            entry
            for entry in compatibility.entries
            if numeric(current) <= numeric(entry["version"]) <= numeric(selected_boot or current)
            and compatibility.supports(entry["version"], target_java)
            and all(entry["java_min"] <= level <= entry["java_max"] for level in source_levels)
        ]
        if not candidates:
            raise ValueError(
                "No verified framework bridge supports both current Java and the requested target"
            )
        bridge = min(candidates, key=lambda e: numeric(e["version"]))
        owner = next(
            (
                name
                for name in ("spring-boot-starter-parent", "spring-boot-dependencies")
                if evidence.owners.get("org.springframework.boot:" + name)
            ),
            None,
        )
        if owner is None:
            raise ValueError("Framework prerequisite requires a resolved Maven parent or BOM owner")
        result.append(
            ModernizationObjective(
                id="java-framework",
                category="compatibility",
                required=True,
                rationale=(
                    f"Prepare Spring Boot {bridge['version']} before Java {target_java} bytecode"
                ),
                evidence_ids=["discovery", "compatibility-" + bridge["version"]],
                depends_on=["java-tooling"] if tooling is not None else [],
                transformations=[
                    make_step(
                        "refinery.PrepareJavaFramework",
                        {
                            "groupId": "org.springframework.boot",
                            "artifactId": owner,
                            "newVersion": bridge["version"],
                            "migrateJakarta": current.startswith("2.")
                            and bridge["version"].startswith("3."),
                        },
                    )
                ],
                completion=CompletionPredicate(
                    kind="receipt",
                    component="spring_boot",
                    modules=[
                        name
                        for name, values in evidence.module_versions.items()
                        if values.get("spring_boot")
                    ]
                    or ["."],
                    version=bridge["version"],
                    no_change_proves_satisfied=True,
                ),
            )
        )
    return result
