"""Bounded options and stable identity for inspected dependency transformations."""

import hashlib
import json
import re

from refinery_ai.models import RecipeRecommendation
from refinery_ai.modernization.models import exact_version

DEPENDENCY_RECIPES = frozenset(
    {
        "org.openrewrite.maven.UpgradeDependencyVersion",
        "org.openrewrite.gradle.UpgradeDependencyVersion",
        "org.openrewrite.maven.UpgradeParentVersion",
    }
)


def validate_options(recipe: str, options: dict[str, str | int | bool]) -> None:
    if recipe == "org.openrewrite.java.UseStaticImport":
        if set(options) != {"methodPattern"} or options["methodPattern"] not in {
            "org.mockito.Mockito mock(..)",
            "org.mockito.Mockito when(..)",
        }:
            raise ValueError("Only bounded Mockito mock/when static imports are supported")
        return
    if recipe in {"refinery.RelocateMySql", "refinery.UpgradeBootFamily"}:
        from refinery_ai.modernization.security import BOOT_FAMILIES

        required = (
            {"newVersion"} if recipe == "refinery.RelocateMySql" else {"property", "newVersion"}
        )
        if set(options) != required or (
            recipe == "refinery.UpgradeBootFamily" and options.get("property") not in BOOT_FAMILIES
        ):
            raise ValueError("Unsupported security repair options")
        if not isinstance(options["newVersion"], str):
            raise ValueError("Exact target version required")
        exact_version(options["newVersion"])
        return
    if recipe in {"refinery.UpgradeSpringBoot", "refinery.PrepareJavaFramework"}:
        if set(options) != {"groupId", "artifactId", "newVersion", "migrateJakarta"}:
            raise ValueError("Unsupported framework options")
        if (
            options["groupId"] != "org.springframework.boot"
            or options["artifactId"]
            not in {"spring-boot-starter-parent", "spring-boot-dependencies"}
            or not isinstance(options["migrateJakarta"], bool)
        ):
            raise ValueError("Unsupported framework owner")
        validate_options(
            "org.openrewrite.maven.UpgradeDependencyVersion",
            {k: v for k, v in options.items() if k != "migrateJakarta"},
        )
        return
    version_recipes = DEPENDENCY_RECIPES | {"org.openrewrite.maven.UpgradePluginVersion"}
    if not options and recipe not in version_recipes:
        return
    if recipe not in version_recipes or set(options) != {"groupId", "artifactId", "newVersion"}:
        raise ValueError("Unsupported recipe or option keys")
    for name in ("groupId", "artifactId"):
        value = options[name]
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
            raise ValueError("Exact dependency coordinates are required")
    value = options["newVersion"]
    if not isinstance(value, str):
        raise ValueError("Exact target version required")
    exact_version(value)


def execution_identity(step: RecipeRecommendation) -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "recipe": step.recipe,
                "artifact": step.recipe_artifact,
                "options": step.options,
                "objective_id": step.objective_id,
                **({"documentation": step.documentation} if step.documentation is not None else {}),
                **({"recipe_lock": step.recipe_lock} if step.recipe_lock is not None else {}),
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


def recipe_entries(
    recipe: str, options: dict[str, str | int | bool]
) -> list[dict[str, dict[str, str | int | bool]]]:
    """Build the bounded, atomic wrapper for a saved transformation."""
    validate_options(recipe, options)
    if recipe == "refinery.RelocateMySql":
        coordinate = {
            "oldGroupId": "mysql",
            "oldArtifactId": "mysql-connector-java",
            "newGroupId": "com.mysql",
            "newArtifactId": "mysql-connector-j",
            "newVersion": options["newVersion"],
        }
        return [
            {
                "org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId": {
                    **coordinate,
                    "changeManagedDependency": True,
                    "overrideManagedVersion": True,
                }
            },
            {"org.openrewrite.maven.ChangeManagedDependencyGroupIdAndArtifactId": coordinate},
        ]
    if recipe == "refinery.UpgradeBootFamily":
        return [
            {
                "org.openrewrite.maven.AddProperty": {
                    "key": options["property"],
                    "value": options["newVersion"],
                }
            },
            {
                "org.openrewrite.maven.ChangePropertyValue": {
                    "key": options["property"],
                    "newValue": options["newVersion"],
                }
            },
        ]
    if recipe not in {"refinery.UpgradeSpringBoot", "refinery.PrepareJavaFramework"}:
        return [{recipe: options}]
    pin = (
        "org.openrewrite.maven.UpgradeParentVersion"
        if options["artifactId"] == "spring-boot-starter-parent"
        else "org.openrewrite.maven.UpgradeDependencyVersion"
    )
    entries = [{pin: {k: v for k, v in options.items() if k != "migrateJakarta"}}]
    if str(options["newVersion"]).startswith("2."):
        # Scan attributed validation usage before changing the parent removes its
        # old transitive API. The starter follows the exact destination release.
        entries.insert(
            0,
            {
                "org.openrewrite.maven.AddDependency": {
                    "groupId": "org.springframework.boot",
                    "artifactId": "spring-boot-starter-validation",
                    "version": options["newVersion"],
                    "onlyIfUsing": "javax.validation..*",
                    "acceptTransitive": False,
                }
            },
        )
    if options["migrateJakarta"]:
        for package in (
            "persistence",
            "servlet",
            "validation",
            "annotation",
            "transaction",
            "inject",
            "activation",
            "xml.bind",
        ):
            entries.append(
                {
                    "org.openrewrite.java.ChangePackage": {
                        "oldPackageName": f"javax.{package}",
                        "newPackageName": f"jakarta.{package}",
                        "recursive": package not in {"annotation", "transaction"},
                    }
                }
            )
    return entries
