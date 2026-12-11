"""Deterministic low-risk cleanup supported by complete, current Sonar evidence."""

import re
from pathlib import Path
from typing import Any

from refinery_ai.migrations.java_source import JavaType, Member, parse_type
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
REQUEST_MAPPINGS = "org.openrewrite.java.spring.NoRequestMappingAnnotation"
ASSERTJ_CHAINED = "org.openrewrite.java.testing.assertj.SimplifyChainedAssertJAssertions"
ASSERTJ_NOT_ZERO = (
    "org.openrewrite.java.testing.assertj.AssertJLongRulesRecipes$AbstractLongAssertIsNotZeroRecipe"
)
SPRING_WEB_ANNOTATIONS = "org.springframework.web.bind.annotation"
HTTP_MAPPINGS = {
    "RequestMapping",
    "GetMapping",
    "PostMapping",
    "PutMapping",
    "DeleteMapping",
    "PatchMapping",
}
NON_MAPPING_ANNOTATIONS = {
    "PreAuthorize": ("org.springframework.security.access.prepost",),
    "PostAuthorize": ("org.springframework.security.access.prepost",),
    "Transactional": (
        "org.springframework.transaction.annotation",
        "jakarta.transaction",
        "javax.transaction",
    ),
    "ResponseBody": (SPRING_WEB_ANNOTATIONS,),
    "ResponseStatus": (SPRING_WEB_ANNOTATIONS,),
    "CrossOrigin": (SPRING_WEB_ANNOTATIONS,),
}
MODERNIZATION_RULES = {
    "java:S4488": (
        "sonar-request-mappings",
        "Use HTTP method-specific Spring MVC annotations while keeping the existing mappings",
        (REQUEST_MAPPINGS,),
    ),
    "java:S5838": (
        "sonar-assertj",
        "Use dedicated AssertJ assertions for the reported chained and numeric assertions",
        (ASSERTJ_CHAINED, ASSERTJ_NOT_ZERO),
    ),
}
MANAGED_RULES = CLEANUP_RULES | MODERNIZATION_RULES.keys()
ARTIFACTS = {
    STATIC_IMPORT: "org.openrewrite:rewrite-java:8.90.2",
    IMPORTS: "org.openrewrite:rewrite-java:8.90.2",
    VISIBILITY: "org.openrewrite.recipe:rewrite-testing-frameworks:3.44.0",
    REQUEST_MAPPINGS: "org.openrewrite.recipe:rewrite-spring:6.37.1",
    ASSERTJ_CHAINED: "org.openrewrite.recipe:rewrite-testing-frameworks:3.44.0",
    ASSERTJ_NOT_ZERO: "org.openrewrite.recipe:rewrite-testing-frameworks:3.44.0",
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


def finding_supported(finding: dict[str, Any], repository: Path | None = None) -> bool:
    """A rule-level binding must not claim unsupported method-specific findings."""
    rule = finding.get("rule")
    message = str(finding.get("message", ""))
    if rule == "java:S4488":
        match = re.fullmatch(
            r'Replace "@RequestMapping\(method = RequestMethod\.(GET|POST|PUT|DELETE|PATCH)\)" '
            r'with "@(Get|Post|Put|Delete|Patch)Mapping"\.?',
            message,
        )
        if not match or match[1].title() != match[2]:
            return False
        location = _java_finding_location(finding, repository)
        if location is None:
            return False
        source, line = location
        unit = parse_type(source)
        if unit is None:
            return False
        for member in unit.members:
            if not any(token.text == "(" for token in member.header) or any(
                token.text == "=" for token in member.header
            ):
                continue
            mappings = [
                annotation
                for annotation in member.annotations
                if annotation.name.rsplit(".", 1)[-1] in HTTP_MAPPINGS
                and unit.owns(annotation.name, SPRING_WEB_ANNOTATIONS)
            ]
            if len(mappings) != 1:
                continue
            annotation = mappings[0]
            if (
                annotation.name.rsplit(".", 1)[-1] == "RequestMapping"
                and source.count("\n", 0, annotation.start) + 1
                <= line
                <= source.count("\n", 0, annotation.end) + 1
            ):
                return True
        return False
    if rule == "java:S5838":
        if message == "Use isNotZero() instead.":
            location = _java_finding_location(finding, repository)
            return bool(
                location
                and re.search(r"\.longValue\s*\(\s*\)", location[0].splitlines()[location[1] - 1])
            )
        return message in {
            "Use assertThat(actual).hasSize(expected) instead.",
            "Use assertThat(actual).isEmpty() instead.",
            "Use assertThat(actual).hasToString(expectedString) instead.",
        }
    if rule == "java:S8924":
        return bool(re.fullmatch(r'Use a static import for "(?:mock|when)"\.', message))
    return rule in CLEANUP_RULES


def _java_finding_location(
    finding: dict[str, Any], repository: Path | None
) -> tuple[str, int] | None:
    if repository is None:
        return None
    try:
        root = repository.resolve()
        relative_path = Path(str(finding.get("path") or ""))
        path = (root / relative_path).resolve()
        line = int(str(finding.get("line")))
        if path.suffix != ".java" or relative_path.is_absolute() or not path.is_relative_to(root):
            return None
        source = path.read_text(encoding="utf-8")
    except (OSError, ValueError, RuntimeError):
        return None
    return (source, line) if 1 <= line <= len(source.splitlines()) else None


def _mapping_companions_safe(unit: JavaType, member: Member) -> bool:
    for annotation in member.annotations:
        name = annotation.name.rsplit(".", 1)[-1]
        if name == "RequestMapping" and unit.owns(annotation.name, SPRING_WEB_ANNOTATIONS):
            continue
        if name in {"Override", "Deprecated", "SuppressWarnings"} and annotation.name == name:
            continue
        if not any(
            unit.owns(annotation.name, package) for package in NON_MAPPING_ANNOTATIONS.get(name, ())
        ):
            return False
    return True


def _request_mapping_scope_supported(repository: Path) -> bool:
    # Rewrite scans more Java files than Sonar. Check even mappings outside the report.
    repository = repository.resolve()
    for directory, subdirectories, files in repository.walk():
        subdirectories[:] = [
            name for name in subdirectories if name not in {".git", ".refinery", "target", "build"}
        ]
        for name in files:
            if not name.endswith(".java"):
                continue
            path = directory / name
            try:
                if not path.resolve().is_relative_to(repository):
                    return False
                source = path.read_text(encoding="utf-8")
            except (OSError, ValueError, RuntimeError):
                return False
            if not re.search(r"@(?:[\w.]+\.)?RequestMapping\s*\(", source):
                continue
            unit = parse_type(source)
            if unit is None:
                return False
            for member in unit.members:
                mappings = [
                    annotation
                    for annotation in member.annotations
                    if annotation.name.rsplit(".", 1)[-1] == "RequestMapping"
                    and unit.owns(annotation.name, SPRING_WEB_ANNOTATIONS)
                ]
                if any(annotation.argument("method") for annotation in mappings) and (
                    len(mappings) != 1 or not _mapping_companions_safe(unit, member)
                ):
                    return False
    return True


def modernization_findings_supported(findings: list[dict[str, Any]], repository: Path) -> bool:
    return all(finding_supported(item, repository) for item in findings) and (
        not any(item["rule"] == "java:S4488" for item in findings)
        or _request_mapping_scope_supported(repository)
    )


def modernization_objectives(
    evidence: ProjectEvidence, catalog: RecipeCatalogSession, dependencies: list[str]
) -> list[ModernizationObjective]:
    findings = fresh_findings(evidence)
    if not findings:
        return []
    objectives = []
    for rule, (objective_id, rationale, recipes) in MODERNIZATION_RULES.items():
        matching = [item for item in findings.values() if item["rule"] == rule]
        if not matching or not modernization_findings_supported(
            matching, evidence.snapshot.repository
        ):
            continue
        if not all(
            catalog.get(recipe) is not None
            and catalog.recipe_artifacts[recipe] == ARTIFACTS[recipe]
            for recipe in recipes
        ):
            continue
        objectives.append(
            ModernizationObjective(
                id=objective_id,
                category="source",
                rationale=rationale,
                required=False,
                evidence_ids=["sonarqube"],
                depends_on=dependencies,
                transformations=[
                    TransformationSpec(
                        recipe=recipe, artifact=ARTIFACTS[recipe], effects=["source"]
                    )
                    for recipe in recipes
                ],
                completion=CompletionPredicate(
                    kind="finding", analyzer="sonarqube", finding_ids=[rule]
                ),
            )
        )
    return objectives
