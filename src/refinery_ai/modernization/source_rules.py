"""Audited Sonar rule-to-recipe bindings; planner claims are not evidence."""

from refinery_ai.modernization.models import ModernizationObjective
from refinery_ai.modernization.source_cleanup import ARTIFACTS, MODERNIZATION_RULES
from refinery_ai.modernization.validation import SOURCE_RECIPES

# Sonar defines S6126 as multiline string concatenation replaceable with text blocks:
# https://community.sonarsource.com/t/38161
# Recipe behavior: https://docs.openrewrite.org/recipes/java/migrate/lang/usetextblocks
SONAR_RULE_RECIPES: dict[str, frozenset[str]] = {
    "java:S1128": frozenset({"org.openrewrite.java.RemoveUnusedImports"}),
    "java:S8924": frozenset({"org.openrewrite.java.UseStaticImport"}),
    "java:S5786": frozenset({"org.openrewrite.java.testing.cleanup.TestsShouldNotBePublic"}),
    "java:S6126": frozenset({"org.openrewrite.java.migrate.lang.UseTextBlocks"}),
    **{rule: frozenset(recipes) for rule, (_, _, recipes) in MODERNIZATION_RULES.items()},
}


def source_objective_supported(objective: ModernizationObjective, target_java: int) -> bool:
    """Require every claimed finding rule and every transformation to be audited.

    Artifact availability and exact catalog identity are separately verified by
    the resolver. This predicate establishes only the semantic source-rule link.
    """
    predicate = objective.completion
    if (
        objective.category != "source"
        or objective.disposition != "executable"
        or objective.target is not None
        or predicate.kind != "finding"
        or predicate.analyzer != "sonarqube"
        or not predicate.finding_ids
        or not objective.transformations
        or any(rule not in SONAR_RULE_RECIPES for rule in predicate.finding_ids)
    ):
        return False
    required = set().union(*(SONAR_RULE_RECIPES[rule] for rule in predicate.finding_ids))
    if "java:S8924" in predicate.finding_ids and {
        step.options.get("methodPattern")
        for step in objective.transformations
        if step.recipe == "org.openrewrite.java.UseStaticImport"
    } != {"org.mockito.Mockito mock(..)", "org.mockito.Mockito when(..)"}:
        return False
    return {step.recipe for step in objective.transformations} == required and all(
        step.recipe in SOURCE_RECIPES
        and SOURCE_RECIPES[step.recipe] <= target_java
        and step.effects == ["source"]
        and source_options_supported(step.recipe, step.options)
        and step.recipe_lock is None
        and step.documentation is None
        and (step.recipe not in ARTIFACTS or step.artifact == ARTIFACTS[step.recipe])
        for step in objective.transformations
    )


def source_options_supported(recipe: str, options: dict[str, str | int | bool]) -> bool:
    from refinery_ai.modernization.transformations import validate_options

    if recipe != "org.openrewrite.java.UseStaticImport":
        return not options
    try:
        validate_options(recipe, options)
    except ValueError:
        return False
    return True
