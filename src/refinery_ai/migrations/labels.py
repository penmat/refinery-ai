"""Shared human-readable migration targets for progress, journals, and commits."""

import re

from refinery_ai.migrations.maven_property import SET_SPRING_BOOT_VERSION_PREFIX
from refinery_ai.migrations.spring_properties import DEFER_DATASOURCE_INITIALIZATION_RECIPE
from refinery_ai.migrations.utf8 import UTF8_APPLICATION_PROPERTIES_RECIPE
from refinery_ai.models import RecipeRecommendation

_COORDINATE_UPGRADES = {
    "org.openrewrite.maven.UpgradeDependencyVersion": "dependency",
    "org.openrewrite.gradle.UpgradeDependencyVersion": "dependency",
    "org.openrewrite.maven.UpgradeParentVersion": "Maven parent",
    "org.openrewrite.maven.UpgradePluginVersion": "Maven plugin",
}


def migration_display_name(recipe: str | RecipeRecommendation, *, title: str | None = None) -> str:
    """Describe a saved target, retaining readable names for legacy recipe strings."""

    if isinstance(recipe, str):
        return title or _recipe_name(recipe)
    step = recipe
    subject = title or _recipe_name(step.recipe)
    version = step.options.get("newVersion")
    if version:
        if step.recipe == "refinery.UpgradeSpringBoot":
            subject = f"Upgrade Spring Boot to {version}"
        elif step.recipe == "refinery.PrepareJavaFramework":
            subject = f"Prepare Java framework with Spring Boot {version}"
        elif step.recipe == "refinery.UpgradeBootFamily" and step.options.get("property"):
            subject = f"Upgrade Boot-managed {step.options['property']} to {version}"
        elif step.recipe == "refinery.RelocateMySql":
            subject = f"Relocate MySQL to com.mysql:mysql-connector-j {version}"
        elif step.recipe in _COORDINATE_UPGRADES:
            group, artifact = step.options.get("groupId"), step.options.get("artifactId")
            if group and artifact:
                subject = (
                    f"Upgrade {_COORDINATE_UPGRADES[step.recipe]} {group}:{artifact} to {version}"
                )

    return " ".join(subject.split())


def _recipe_name(recipe: str) -> str:
    """Turn a fully qualified recipe class into a concise progress label."""

    if recipe == UTF8_APPLICATION_PROPERTIES_RECIPE:
        return "Convert application properties to UTF-8"
    if recipe == DEFER_DATASOURCE_INITIALIZATION_RECIPE:
        return "Defer datasource initialization"
    if recipe.startswith(SET_SPRING_BOOT_VERSION_PREFIX):
        version = recipe.removeprefix(SET_SPRING_BOOT_VERSION_PREFIX)
        return f"Set Spring Boot version to {version}"
    name = recipe.rsplit(".", maxsplit=1)[-1]
    java_upgrade = re.fullmatch(r"Java(\d+)(?:to|To)Java(\d+)", name)
    if java_upgrade:
        return f"Java {java_upgrade.group(1)} → Java {java_upgrade.group(2)}"
    upgrade = re.fullmatch(r"UpgradeToJava(\d+)", name)
    if upgrade:
        return f"Upgrade to Java {upgrade.group(1)}"
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return words.replace(" To ", " → ")
