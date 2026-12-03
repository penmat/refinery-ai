"""Deterministic low-risk cleanup supported by complete, current Sonar evidence."""

import re
from typing import Any

from refinery_ai.modernization.evidence import ProjectEvidence
from refinery_ai.modernization.models import (
    CompletionPredicate,
    ModernizationObjective,
    TransformationSpec,
)
from refinery_ai.recipes.catalog import RecipeCatalogSession

CLEANUP_RULES = frozenset({"java:S1128", "java:S8924", "java:S5786"})
STATIC_IMPORT = "org.openrewrite.java.UseStaticImport"
IMPORTS = "org.openrewrite.java.RemoveUnusedImports"
VISIBILITY = "org.openrewrite.java.testing.cleanup.TestsShouldNotBePublic"
ARTIFACTS = {
    STATIC_IMPORT: "org.openrewrite:rewrite-java:8.90.2",
    IMPORTS: "org.openrewrite:rewrite-java:8.90.2",
    VISIBILITY: "org.openrewrite.recipe:rewrite-testing-frameworks:3.44.0",
}


def fresh_findings(evidence: ProjectEvidence) -> dict[str, dict[str, Any]] | None:
    from refinery_ai.modernization.sonar_coverage import _read

    findings, valid, complete = _read(evidence.references)
    if (
        not valid
        or not complete
        or not evidence.source_fingerprint
        or not any(
            a.analyzer == "sonarqube"
            and a.status == "completed"
            and a.fingerprint == evidence.source_fingerprint
            for a in evidence.analysis
        )
    ):
        return None
    return findings


def cleanup_objective(
    evidence: ProjectEvidence,
    target_java: int,
    catalog: RecipeCatalogSession,
    dependencies: list[str],
) -> ModernizationObjective | None:
    findings = fresh_findings(evidence)
    if findings is None or target_java < 8:
        return None
    rules = {str(f["rule"]) for f in findings.values()} & CLEANUP_RULES
    if any(f["rule"] == "java:S8924" and not finding_supported(f) for f in findings.values()):
        rules.discard("java:S8924")
    steps: list[TransformationSpec] = []
    covered = []
    # Leave import removal last so other cleanup cannot leave redundant imports.
    for rule, recipe in [
        ("java:S8924", STATIC_IMPORT),
        ("java:S5786", VISIBILITY),
        ("java:S1128", IMPORTS),
    ]:
        if rule not in rules or catalog.get(recipe) is None:
            continue
        if catalog.recipe_artifacts[recipe] != ARTIFACTS[recipe]:
            continue
        options: list[dict[str, str | int | bool]] = (
            [{"methodPattern": f"org.mockito.Mockito {method}(..)"} for method in ("mock", "when")]
            if recipe == STATIC_IMPORT
            else [{}]
        )
        steps.extend(
            TransformationSpec(
                recipe=recipe, artifact=ARTIFACTS[recipe], options=value, effects=["source"]
            )
            for value in options
        )
        covered.append(rule)
    if not steps:
        return None
    return ModernizationObjective(
        id="sonar-safe-cleanup",
        category="source",
        required=False,
        rationale=(
            "Clean unused imports, Mockito static calls, and redundant "
            "JUnit5 visibility reported by Sonar"
        ),
        evidence_ids=["sonarqube"],
        depends_on=list(dict.fromkeys(dependencies)),
        transformations=steps,
        completion=CompletionPredicate(kind="finding", analyzer="sonarqube", finding_ids=covered),
    )


def finding_supported(finding: dict[str, Any]) -> bool:
    """A rule-level binding must not claim unsupported method-specific findings."""
    return finding.get("rule") in CLEANUP_RULES and (
        finding["rule"] != "java:S8924"
        or bool(
            re.fullmatch(
                r'Use a static import for "(?:mock|when)"\.', str(finding.get("message", ""))
            )
        )
    )
