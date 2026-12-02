import json
from pathlib import Path

import pytest
from test_modernization_resolver import evidence

from refinery_ai.config import Settings
from refinery_ai.modernization.resolver import DestinationChoices, resolve_intent
from refinery_ai.recipes.catalog import RecipeCatalogSession
from refinery_ai.recipes.sources import RecipeSource


def catalog():
    data = json.loads(
        (
            Path(__file__).parents[1] / "src/refinery_ai/modernization/data/core-recipes.json"
        ).read_text()
    )
    sources = [
        RecipeSource.model_validate(
            {k: v for k, v in d.items() if k not in {"options_metadata", "descriptor_digest"}}
        )
        for d in data
    ]
    for name, children in [
        (
            "UpgradeBuildToJava21",
            [{"org.openrewrite.java.migrate.UpgradeJavaVersion": {"version": 21}}],
        ),
        (
            "UpgradeToJava21",
            [
                "org.openrewrite.java.migrate.UpgradeBuildToJava21",
                {
                    "org.openrewrite.maven.UpgradePluginVersion": {
                        "groupId": "org.jacoco",
                        "artifactId": "jacoco-maven-plugin",
                        "newVersion": "0.8.11",
                    }
                },
            ],
        ),
    ]:
        sources.append(
            RecipeSource(
                recipe="org.openrewrite.java.migrate." + name,
                display_name=name,
                description="Test Java recipe.",
                repository="openrewrite/rewrite-migrate-java",
                file_path="java.yml",
                recipe_list=children,
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
            )
        )
    return RecipeCatalogSession(sources)


class Planner:
    def resolve(self, request):
        return DestinationChoices(spring_boot_version="3.5.16", rationale="Upgrade platform")


def project(tmp_path):
    (tmp_path / "pom.xml").write_text(
        "<project><build><plugins><plugin><groupId>org.jacoco</groupId><artifactId>jacoco-maven-plugin</artifactId><version>0.8.7</version></plugin></plugins></build></project>"
    )
    observed = evidence(tmp_path)
    observed.snapshot.java_version = "8"
    observed.snapshot.spring_boot_version = "2.6.2"
    observed.snapshot.build_files = [Path("pom.xml")]
    observed.module_versions = {".": {"java": "8", "spring_boot": "2.6.2"}}
    observed.owners = {
        "org.springframework.boot:spring-boot-starter-parent": {
            "kind": "parent",
            "version": "2.6.2",
            "path": "pom.xml",
        }
    }
    return observed


def test_full_java_has_verified_prerequisites_and_a_frozen_composite(tmp_path):
    plan = resolve_intent(
        tmp_path,
        21,
        "full",
        Settings(),
        planner=Planner(),
        evidence=project(tmp_path),
        catalog=catalog(),
    )
    assert not plan.blocked_reasons
    objectives = {o.id: o for o in plan.objectives}
    java = objectives["java"]
    assert java.transformations[0].recipe.endswith("UpgradeToJava21")
    assert java.transformations[0].recipe_lock is not None
    assert set(java.depends_on) == {"java-tooling", "java-framework"}
    bridge = objectives["java-framework"]
    assert bridge.transformations[0].options["newVersion"] == "2.7.18"
    assert bridge.completion.kind == "receipt"
    assert bridge.target is None
    assert objectives["spring-boot"].depends_on == ["java"]
    tools = objectives["java-tooling"].transformations[0]
    assert tools.recipe == "refinery.PrepareJavaTooling"
    assert any(
        entry.get("org.openrewrite.maven.UpgradePluginVersion", {}).get("newVersion") == "0.8.11"
        for doc in tools.recipe_lock["documents"]
        for entry in doc["recipeList"]
        if isinstance(entry, dict)
    )


def test_minimal_java_keeps_build_only_recipe_without_full_prerequisites(tmp_path):
    plan = resolve_intent(
        tmp_path,
        21,
        "minimal",
        Settings(),
        planner=Planner(),
        evidence=project(tmp_path),
        catalog=catalog(),
    )
    java = next(o for o in plan.objectives if o.id == "java")
    assert java.transformations[0].recipe.endswith("UpgradeBuildToJava21")
    assert java.transformations[0].recipe_lock is None
    assert not java.depends_on


def test_framework_prerequisite_requires_observed_compatible_version(tmp_path):
    from types import SimpleNamespace

    from refinery_ai.modernization.progress import check_objectives

    observed = project(tmp_path)
    plan = resolve_intent(
        tmp_path, 21, "full", Settings(), planner=Planner(), evidence=observed, catalog=catalog()
    )
    bridge = next(o for o in plan.objectives if o.id == "java-framework")
    step = bridge.transformations[0]
    receipt = SimpleNamespace(
        recipe=SimpleNamespace(
            recipe=step.recipe,
            recipe_artifact=step.artifact,
            options=step.options,
            recipe_lock=step.recipe_lock,
            objective_id=bridge.id,
        ),
        execution=SimpleNamespace(green=True),
        verification=SimpleNamespace(green=True),
    )

    def status():
        return next(
            o.status
            for o in check_objectives(plan, observed, [receipt])
            if o.objective_id == bridge.id
        )

    assert status() == "pending"
    observed.module_versions["."]["spring_boot"] = "2.7.18"
    assert status() == "satisfied"
    observed.module_versions["."]["spring_boot"] = "3.5.16"
    assert status() == "satisfied"
    observed.module_versions["child"] = {"java": "21", "spring_boot": "2.6.2"}
    assert status() == "pending"


def test_full_mixed_framework_versions_fail_closed(tmp_path):
    observed = project(tmp_path)
    observed.snapshot.spring_boot_version = "3.5.16"
    observed.module_versions["."]["spring_boot"] = "3.5.16"
    observed.module_versions["child"] = {"java": "8", "spring_boot": "2.6.2"}
    plan = resolve_intent(
        tmp_path, 21, "full", Settings(), planner=Planner(), evidence=observed, catalog=catalog()
    )
    assert any("Mixed framework versions" in reason for reason in plan.blocked_reasons)


def test_bridge_cannot_ignore_a_previously_detected_framework_module(tmp_path):
    from types import SimpleNamespace

    from refinery_ai.modernization.progress import check_objectives

    observed = project(tmp_path)
    observed.module_versions["child"] = {"java": "8", "spring_boot": "2.6.2"}
    plan = resolve_intent(
        tmp_path, 21, "full", Settings(), planner=Planner(), evidence=observed, catalog=catalog()
    )
    bridge = next(o for o in plan.objectives if o.id == "java-framework")
    step = bridge.transformations[0]
    receipt = SimpleNamespace(
        recipe=SimpleNamespace(
            recipe=step.recipe,
            recipe_artifact=step.artifact,
            options=step.options,
            recipe_lock=step.recipe_lock,
            objective_id=bridge.id,
        ),
        execution=SimpleNamespace(green=True),
        verification=SimpleNamespace(green=True),
    )
    observed.module_versions["."]["spring_boot"] = "2.7.18"
    observed.module_versions["child"]["spring_boot"] = None
    states = check_objectives(plan, observed, [receipt])
    assert next(o.status for o in states if o.objective_id == bridge.id) == "pending"


@pytest.mark.parametrize("version", ["2.2.6.RELEASE", "2.2.6"])
def test_parking_framework_release_selects_java_bridge(tmp_path, version):
    observed = project(tmp_path)
    observed.snapshot.java_version = "9"
    observed.snapshot.spring_boot_version = version
    observed.module_versions = {".": {"java": "9", "spring_boot": version}}
    plan = resolve_intent(
        tmp_path, 21, "full", Settings(), planner=Planner(), evidence=observed, catalog=catalog()
    )
    assert not plan.blocked_reasons
    bridge = next(o for o in plan.objectives if o.id == "java-framework")
    assert bridge.transformations[0].options["newVersion"] == "2.7.18"


@pytest.mark.parametrize(
    "version", ["2.2.6.RC1", "2.2.6.M1", "2.2.6-SNAPSHOT", "2.2.6.RELEASE.bad"]
)
def test_unknown_or_prerelease_framework_still_blocks_ordering(tmp_path, version):
    observed = project(tmp_path)
    observed.snapshot.spring_boot_version = version
    observed.module_versions["."]["spring_boot"] = version
    plan = resolve_intent(
        tmp_path, 21, "full", Settings(), planner=Planner(), evidence=observed, catalog=catalog()
    )
    assert any("qualified version" in reason for reason in plan.blocked_reasons)
