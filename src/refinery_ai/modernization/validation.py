"""Deterministic boundaries around model-selected destinations and batches."""

import json
import re
from pathlib import Path

from refinery_ai.models import RecipePlan
from refinery_ai.modernization.models import (
    ModernizationIntentPlan,
    TransformationSpec,
    exact_version,
)
from refinery_ai.modernization.policy import mode_policy
from refinery_ai.modernization.source_cleanup import (
    ASSERTJ_CHAINED,
    ASSERTJ_NOT_ZERO,
    REQUEST_MAPPINGS,
)
from refinery_ai.modernization.transformations import DEPENDENCY_RECIPES, validate_options
from refinery_ai.recipes.catalog import RecipeCatalogSession

# Compiled, source-only transformations whose minimum JDK and effects are audited.
SOURCE_RECIPES = {
    "org.openrewrite.java.RemoveUnusedImports": 8,
    "org.openrewrite.java.UseStaticImport": 8,
    "org.openrewrite.java.testing.cleanup.TestsShouldNotBePublic": 8,
    "org.openrewrite.java.migrate.lang.UseTextBlocks": 17,
    "org.openrewrite.java.migrate.util.UseListOf": 11,
    REQUEST_MAPPINGS: 8,
    ASSERTJ_CHAINED: 8,
    ASSERTJ_NOT_ZERO: 8,
}


def validate_transformation_scope(
    step: TransformationSpec, mode: str, catalog: RecipeCatalogSession
) -> None:
    if not set(step.effects) <= mode_policy(mode).categories:
        raise ValueError("Transformation exceeds mode scope")
    if len(step.artifact.split(":")) != 3:
        raise ValueError("Concrete recipe artifact required")
    exact_version(step.artifact.rsplit(":", 1)[1])
    validate_options(step.recipe, step.options)
    if step.documentation is not None:
        from refinery_ai.documentation_support import DocumentationPlan

        saved = DocumentationPlan.model_validate(step.documentation)
        if (
            mode != "full"
            or step.recipe != "refinery.UpgradeSpringBoot"
            or step.recipe_lock is not None
            or step.options.get("newVersion") != saved.target_boot
        ):
            raise ValueError("Documentation migration is outside the saved full-mode Boot target")
    if step.recipe not in catalog.inspected_recipes:
        raise ValueError(f"Recipe composition not inspected: {step.recipe}")
    if catalog.get(step.recipe) is None:
        raise ValueError("Recipe absent from inspected catalog")
    if catalog.recipe_artifacts[step.recipe] != step.artifact:
        raise ValueError("Recipe artifact differs from inspected catalog artifact")

    def inspect_versions(recipe: str, trail: frozenset[str]) -> None:
        if recipe in trail:
            raise ValueError("Recipe composition cycle")
        item = catalog.get(recipe)
        if item is None:
            return
        for child in item.recipe_list:
            if isinstance(child, str):
                inspect_versions(child, trail | {recipe})
            else:
                for name, options in child.items():
                    if isinstance(options, dict):
                        for key, value in options.items():
                            if key.lower() in {"newversion", "version", "gradleversion"}:
                                exact_version(str(value))
                    inspect_versions(name, trail | {recipe})

    if step.recipe_lock is not None:
        from refinery_ai.recipes.locking import LockedRecipe

        locked = LockedRecipe.model_validate(step.recipe_lock)
        if (
            mode != "full"
            or step.options
            or locked.original_recipe != step.recipe
            or not (
                re.fullmatch(r"org\.openrewrite\.java\.migrate\.UpgradeToJava\d+", step.recipe)
                or step.recipe == "refinery.PrepareJavaTooling"
            )
        ):
            raise ValueError("Frozen recipes are only supported for full Java migrations")
    else:
        inspect_versions(step.recipe, frozenset())
    if mode == "minimal" and step.recipe != "refinery.UpgradeSpringBoot":
        if not re.fullmatch(r"org\.openrewrite\.java\.migrate\.UpgradeBuildToJava\d+", step.recipe):
            raise ValueError("Minimal requires a verified build-only transformation")

        def inspect(recipe: str, trail: frozenset[str]) -> None:
            if recipe in trail:
                raise ValueError("Recipe composition cycle")
            item = catalog.get(recipe)
            if item is None or not item.recipe_list:
                if recipe != "org.openrewrite.java.migrate.UpgradeJavaVersion":
                    raise ValueError(f"Unknown minimal recipe effects: {recipe}")
                return
            for child in item.recipe_list:
                name = child if isinstance(child, str) else next(iter(child))
                inspect(name, trail | {recipe})

        inspect(step.recipe, frozenset())


def validate_intent(plan: ModernizationIntentPlan, catalog: RecipeCatalogSession) -> None:
    ModernizationIntentPlan.model_validate(plan.model_dump())
    for objective in plan.objectives:
        if objective.disposition == "advisory":
            continue
        if objective.category == "source" and objective.completion.kind == "finding":
            from refinery_ai.modernization.source_rules import source_objective_supported

            if not source_objective_supported(objective, plan.requested_jdk):
                raise ValueError("Source recipe does not cover the saved finding rule")
        for step in objective.transformations:
            validate_transformation_scope(step, plan.mode, catalog)
            if step.recipe in {"refinery.RelocateMySql", "refinery.UpgradeBootFamily"}:
                from refinery_ai.modernization.security import boot_family_property

                target = objective.target
                if (
                    plan.mode != "full"
                    or objective.category != "security"
                    or target is None
                    or target.component != "dependency"
                ):
                    raise ValueError("Security repair requires a full-mode dependency target")
                if step.recipe == "refinery.RelocateMySql" and (
                    (target.group, target.artifact) != ("com.mysql", "mysql-connector-j")
                    or target.version != step.options["newVersion"]
                ):
                    raise ValueError("Relocation differs from saved target")
                if step.recipe == "refinery.UpgradeBootFamily" and (
                    boot_family_property(target.group or "") != step.options["property"]
                    or target.version.split(".")[0] != str(step.options["newVersion"]).split(".")[0]
                ):
                    raise ValueError("Family repair differs from saved target")
                if step.recipe == "refinery.UpgradeBootFamily":
                    prop = step.options["property"]
                    if prop in {
                        "postgresql.version",
                        "tomcat.version",
                        "log4j2.version",
                        "spring-framework.version",
                    }:
                        if target.version != step.options["newVersion"]:
                            raise ValueError("Family property differs from saved target")
                    else:
                        proven = False
                        for reference in plan.evidence:
                            if reference.id not in target.evidence_ids:
                                continue
                            try:
                                proof = json.loads(reference.detail)
                            except (ValueError, TypeError):
                                continue
                            if (
                                isinstance(proof, dict)
                                and proof.get("kind") == "boot-family-resolution"
                                and proof.get("property") == prop
                                and proof.get("property_version") == step.options["newVersion"]
                                and isinstance(proof.get("members"), dict)
                                and proof["members"].get(f"{target.group}:{target.artifact}")
                                == target.version
                            ):
                                proven = True
                        if not proven:
                            raise ValueError("Family target lacks exact saved member resolution")
            match = re.search(r"Upgrade(?:Build)?ToJava(\d+)", step.recipe)
            if match and int(match[1]) > plan.requested_jdk:
                raise ValueError("Recipe raises Java beyond saved target")
            if step.recipe in DEPENDENCY_RECIPES or step.recipe == "refinery.UpgradeSpringBoot":
                target = objective.target
                framework_pin = (
                    target is not None
                    and target.component == "spring_boot"
                    and step.options.get("groupId") == "org.springframework.boot"
                    and step.options.get("artifactId")
                    in {"spring-boot-starter-parent", "spring-boot-dependencies"}
                    and step.options.get("newVersion") == target.version
                )
                if not framework_pin and (
                    target is None
                    or step.options
                    != {
                        "groupId": target.group,
                        "artifactId": target.artifact,
                        "newVersion": target.version,
                    }
                ):
                    raise ValueError("Dependency options differ from saved target")


def validate_batch(
    batch: RecipePlan, intent: ModernizationIntentPlan, state_directory: Path = Path(".refinery")
) -> None:
    from refinery_ai.modernization.documentation_revalidation import documentation_matches

    objectives = {o.id: o for o in intent.objectives if o.disposition == "executable"}
    for step in batch.recommendations:
        objective = objectives.get(step.objective_id or "")
        if objective is None or not any(
            t.recipe == step.recipe
            and t.options == step.options
            and t.recipe_lock == step.recipe_lock
            and t.migration_contract == step.migration_contract
            and documentation_matches(
                intent, objective.id, t.documentation, step.documentation, state_directory
            )
            and t.artifact == step.recipe_artifact
            for t in objective.transformations
        ):
            raise ValueError("Batch transformation is outside the saved destination")
