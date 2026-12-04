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
        required = {"groupId", "artifactId", "newVersion", "migrateJakarta"}
        companions = {
            "thymeleafVersion",
            "thymeleafSecurityVersion",
            "mybatisVersion",
            "legacyJaxbVersion",
            "removeLegacyAzureBom",
            "migrateLegacyGoogleSso",
            "preserveLegacyHibernateSequence",
            "h2Version",
            "saTokenVersion",
            "preserveLegacyWebDavMethods",
            "preserveLegacyH2Keywords",
            "deferLegacyDriveContext",
        }
        if not required <= options.keys() or options.keys() - required - companions:
            raise ValueError("Unsupported framework options")
        dav_options = {"saTokenVersion", "preserveLegacyWebDavMethods"}
        if options.keys() & dav_options and (
            not dav_options <= options.keys()
            or options.get("saTokenVersion") != "1.46.0"
            or not str(options["newVersion"]).startswith("3.5.")
        ):
            raise ValueError("WebDAV compatibility requires verified SaToken 1.46.0 / Boot 3.5")
        drive_options = {"h2Version", "preserveLegacyH2Keywords", "deferLegacyDriveContext"}
        if options.keys() & drive_options and (
            not drive_options <= options.keys()
            or not str(options["newVersion"]).startswith("3.5.")
            or re.fullmatch(r"2\.\d+\.\d+", str(options.get("h2Version", ""))) is None
        ):
            raise ValueError("Legacy drive compatibility requires a complete Boot 3.5 / H2 2 plan")
        for name in options.keys() & companions:
            value = options[name]
            if recipe != "refinery.UpgradeSpringBoot" or not str(options["newVersion"]).startswith(
                "3."
            ):
                raise ValueError("Companion replacement requires an exact Boot 3 destination")
            if name in {
                "removeLegacyAzureBom",
                "migrateLegacyGoogleSso",
                "preserveLegacyHibernateSequence",
                "preserveLegacyH2Keywords",
                "deferLegacyDriveContext",
                "preserveLegacyWebDavMethods",
            }:
                if value is not True:
                    raise ValueError("Compatibility flags must be explicitly enabled")
                continue
            if not isinstance(value, str):
                raise ValueError("Exact companion version required")
            exact_version(value)
            if name == "legacyJaxbVersion" and value != "2.3.1":
                raise ValueError("Only verified legacy JAXB 2.3.1 is supported")
        if (
            options["groupId"] != "org.springframework.boot"
            or options["artifactId"]
            not in {"spring-boot-starter-parent", "spring-boot-dependencies"}
            or not isinstance(options["migrateJakarta"], bool)
        ):
            raise ValueError("Unsupported framework owner")
        validate_options(
            "org.openrewrite.maven.UpgradeDependencyVersion",
            {k: v for k, v in options.items() if k in {"groupId", "artifactId", "newVersion"}},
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
    entries = [
        {pin: {k: v for k, v in options.items() if k in {"groupId", "artifactId", "newVersion"}}}
    ]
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
    from refinery_ai.modernization.boot_companions import THYMELEAF_COMPANIONS

    for group, previous, replacement, option in THYMELEAF_COMPANIONS:
        if option not in options:
            continue
        entries.extend(
            [
                {
                    "org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId": {
                        "oldGroupId": group,
                        "oldArtifactId": previous,
                        "newArtifactId": replacement,
                        "newVersion": options[option],
                        "overrideManagedVersion": False,
                    }
                },
                {
                    "org.openrewrite.java.ChangePackage": {
                        "oldPackageName": "org.thymeleaf.spring5"
                        if option == "thymeleafVersion"
                        else "org.thymeleaf.extras.springsecurity5",
                        "newPackageName": "org.thymeleaf.spring6"
                        if option == "thymeleafVersion"
                        else "org.thymeleaf.extras.springsecurity6",
                        "recursive": True,
                    }
                },
            ]
        )
    if "saTokenVersion" in options:
        entries.extend(
            [
                {
                    "org.openrewrite.maven.ChangeDependencyGroupIdAndArtifactId": {
                        "oldGroupId": "cn.dev33",
                        "oldArtifactId": "sa-token-spring-boot-starter",
                        "newArtifactId": "sa-token-spring-boot3-starter",
                        "newVersion": options["saTokenVersion"],
                        "overrideManagedVersion": True,
                    }
                },
                {
                    "org.openrewrite.maven.UpgradeDependencyVersion": {
                        "groupId": "cn.dev33",
                        "artifactId": "sa-token-spring-boot3-starter",
                        "newVersion": options["saTokenVersion"],
                    }
                },
            ]
        )
    if "h2Version" in options:
        entries.append(
            {
                "org.openrewrite.maven.UpgradeDependencyVersion": {
                    "groupId": "com.h2database",
                    "artifactId": "h2",
                    "newVersion": options["h2Version"],
                }
            }
        )
    if "mybatisVersion" in options:
        entries.append(
            {
                "org.openrewrite.maven.UpgradeDependencyVersion": {
                    "groupId": "org.mybatis.spring.boot",
                    "artifactId": "mybatis-spring-boot-starter",
                    "newVersion": options["mybatisVersion"],
                }
            }
        )
    if options.get("removeLegacyAzureBom"):
        entries.append(
            {
                "org.openrewrite.maven.RemoveManagedDependency": {
                    "groupId": "com.microsoft.azure",
                    "artifactId": "azure-spring-boot-bom",
                }
            }
        )
    if "legacyJaxbVersion" in options:
        entries.append(
            {
                "org.openrewrite.maven.AddDependency": {
                    "groupId": "javax.xml.bind",
                    "artifactId": "jaxb-api",
                    "version": options["legacyJaxbVersion"],
                    "onlyIfUsing": "io.jsonwebtoken..*",
                    "acceptTransitive": False,
                }
            }
        )
    return entries
