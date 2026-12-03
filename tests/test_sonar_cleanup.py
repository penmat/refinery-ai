"""Automatic bounded cleanup from complete Sonar evidence."""

import json
from types import SimpleNamespace

import pytest
from test_modernization_resolver import Planner, evidence
from test_modernization_sonar_coverage import finding, reference

from refinery_ai.config import Settings
from refinery_ai.modernization.models import (
    AnalysisAvailability,
)
from refinery_ai.modernization.resolver import resolve_intent
from refinery_ai.recipes.catalog import RecipeCatalogSession
from refinery_ai.recipes.sources import RecipeSource


def observed(root):
    result = evidence(root)
    items = [
        dict(finding(str(i)), rule=rule, message=message, path="src/test/java/Test.java")
        for i, (rule, message) in enumerate(
            [
                ("java:S1128", "Remove unused import"),
                ("java:S8924", 'Use a static import for "mock".'),
                ("java:S8924", 'Use a static import for "when".'),
                (
                    "java:S5786",
                    "Remove redundant visibility modifiers from this test class and its methods.",
                ),
            ]
        )
    ]
    result.references.append(reference(items))
    result.findings = {"sonarqube": [f["rule"] for f in items]}
    result.analysis = [
        AnalysisAvailability(
            analyzer="sonarqube", status="completed", fingerprint=result.source_fingerprint
        )
    ]
    return result


def catalog():
    from pathlib import Path

    data = json.loads(Path("src/refinery_ai/modernization/data/core-recipes.json").read_text())
    return RecipeCatalogSession(
        [
            RecipeSource.model_validate(
                {
                    k: v
                    for k, v in item.items()
                    if k not in {"options_metadata", "descriptor_digest"}
                }
            )
            for item in data
        ]
    )


def cleanup(root, **overrides):
    from refinery_ai.modernization.source_cleanup import cleanup_objective

    return cleanup_objective(
        overrides.get("evidence", observed(root)),
        21,
        overrides.get("catalog", catalog()),
        ["java", "spring-boot"],
    )


def test_three_rules_form_one_bounded_post_platform_objective(tmp_path):
    objective = cleanup(tmp_path)
    assert objective.depends_on == ["java", "spring-boot"]
    assert set(objective.completion.finding_ids) == {"java:S1128", "java:S8924", "java:S5786"}
    assert len(objective.transformations) == 4
    assert objective.transformations[-1].recipe.endswith("RemoveUnusedImports")
    assert {t.options.get("methodPattern") for t in objective.transformations if t.options} == {
        "org.mockito.Mockito mock(..)",
        "org.mockito.Mockito when(..)",
    }
    assert all(t.effects == ["source"] for t in objective.transformations)


@pytest.mark.parametrize("condition", ["stale", "partial", "missing", "unknown_method"])
def test_untrusted_or_unsupported_evidence_does_not_schedule_rule(tmp_path, condition):
    result = observed(tmp_path)
    if condition == "stale":
        result.analysis[0].fingerprint = "old"
    elif condition == "partial":
        payload = json.loads(result.references[-1].detail)
        payload["completeness"] = 0.5
        result.references[-1].detail = json.dumps(payload)
    elif condition == "missing":
        result.references.pop()
    else:
        payload = json.loads(result.references[-1].detail)
        payload["findings"][1]["message"] = 'Use a static import for "verify".'
        result.references[-1].detail = json.dumps(payload)
    objective = cleanup(tmp_path, evidence=result)
    if condition == "unknown_method":
        assert "java:S8924" not in objective.completion.finding_ids
    else:
        assert objective is None


def test_full_followup_generates_cleanup_without_model_suggestions(tmp_path):
    plan = resolve_intent(
        tmp_path,
        17,
        "full",
        Settings(),
        planner=Planner(),
        evidence=observed(tmp_path),
        catalog=catalog(),
        followup=True,
    )
    assert not plan.blocked_reasons
    source = [o for o in plan.objectives if o.category == "source"]
    assert len(source) == 1
    assert source[0].disposition == "executable"


@pytest.mark.parametrize("mode", ["minimal", "recommended"])
def test_other_modes_do_not_automatically_add_cleanup(tmp_path, mode):
    plan = resolve_intent(
        tmp_path,
        17,
        mode,
        Settings(),
        planner=Planner(),
        evidence=observed(tmp_path),
        catalog=catalog(),
    )
    assert not [o for o in plan.objectives if o.category == "source"]


def test_static_import_options_are_narrow(tmp_path):
    from refinery_ai.modernization.transformations import validate_options

    recipe = "org.openrewrite.java.UseStaticImport"
    validate_options(recipe, {"methodPattern": "org.mockito.Mockito mock(..)"})
    for options in [
        {},
        {"methodPattern": "org.mockito.Mockito *(..)"},
        {"methodPattern": "java.lang.System exit(..)"},
    ]:
        with pytest.raises(ValueError):
            validate_options(recipe, options)


def test_cleanup_completion_requires_receipts_and_fresh_complete_absence(tmp_path):
    from refinery_ai.modernization.models import ModernizationIntentPlan
    from refinery_ai.modernization.progress import check_objectives

    objective = cleanup(tmp_path)
    objective.depends_on = []
    plan = ModernizationIntentPlan(
        repository=tmp_path,
        source_revision="r",
        build_fingerprint="b",
        source_fingerprint="s",
        requested_jdk=21,
        evidence=observed(tmp_path).references,
        objectives=[objective],
    )
    result = observed(tmp_path)
    result.findings = {"sonarqube": []}
    result.references[-1] = reference([])
    receipts = [
        SimpleNamespace(
            recipe=SimpleNamespace(
                recipe=t.recipe,
                recipe_artifact=t.artifact,
                options=t.options,
                recipe_lock=None,
                documentation=None,
                objective_id=objective.id,
            ),
            execution=SimpleNamespace(green=True),
            verification=SimpleNamespace(green=True),
        )
        for t in objective.transformations
    ]
    assert check_objectives(plan, result, [])[0].status == "pending"
    assert check_objectives(plan, result, receipts)[0].status == "satisfied"
    result.analysis[0].fingerprint = "old"
    assert check_objectives(plan, result, receipts)[0].status != "satisfied"
    result.analysis[0].fingerprint = result.source_fingerprint
    result.references[-1] = reference([], completeness=0.5)
    assert check_objectives(plan, result, receipts)[0].status != "satisfied"


def test_missing_catalog_recipe_only_defers_its_rule(tmp_path):
    sources = [s for s in catalog()._sources if not s.recipe.endswith("TestsShouldNotBePublic")]
    objective = cleanup(tmp_path, catalog=RecipeCatalogSession(sources))
    assert set(objective.completion.finding_ids) == {"java:S1128", "java:S8924"}


def test_batch_waits_for_framework_and_persists_exact_options(tmp_path):
    from refinery_ai.models import RecipePlan
    from refinery_ai.modernization.batching import plan_batch
    from refinery_ai.modernization.models import (
        CompletionPredicate,
        ModernizationIntentPlan,
        ModernizationObjective,
    )
    from refinery_ai.modernization.progress import ModernizationProgress, ObjectiveProgress
    from refinery_ai.modernization.store import IntentPlanStore, intent_digest
    from refinery_ai.modernization.validation import validate_batch
    from refinery_ai.planning_artifacts import MigrationPlanStore

    objective = cleanup(tmp_path)
    platforms = [
        ModernizationObjective(
            id=name,
            category="compatibility",
            rationale="Platform",
            evidence_ids=[],
            completion=CompletionPredicate(kind="receipt"),
        )
        for name in objective.depends_on
    ]
    plan = ModernizationIntentPlan(
        repository=tmp_path,
        source_revision="r",
        build_fingerprint="b",
        source_fingerprint="s",
        requested_jdk=21,
        evidence=observed(tmp_path).references,
        objectives=[*platforms, objective],
    )
    IntentPlanStore(tmp_path).save(plan)
    resumed = IntentPlanStore(tmp_path).load(plan.plan_id)
    assert intent_digest(resumed) == intent_digest(plan)
    progress = ModernizationProgress(
        plan_id=plan.plan_id,
        plan_digest=intent_digest(plan),
        expected_revision="r",
        build_fingerprint="b",
        source_fingerprint="s",
        settings_digest="settings",
        objectives=[
            ObjectiveProgress(objective_id="java", status="satisfied"),
            ObjectiveProgress(objective_id="spring-boot", status="pending"),
            ObjectiveProgress(objective_id=objective.id),
        ],
    )
    assert not plan_batch(resumed, progress, observed(tmp_path), Settings()).plan.recommendations
    progress.objectives[1].status = "satisfied"
    report = plan_batch(resumed, progress, observed(tmp_path), Settings())
    assert len(report.plan.recommendations) == 4
    saved = MigrationPlanStore(tmp_path).load(report.run_id)
    assert saved.steps[0].options == {"methodPattern": "org.mockito.Mockito mock(..)"}
    saved.steps[0].options = {"methodPattern": "org.mockito.Mockito *(..)"}
    with pytest.raises(ValueError, match="outside"):
        validate_batch(RecipePlan(recommendations=saved.steps), resumed)


def test_mapping_rejects_wrong_options_or_missing_half_of_mockito_cleanup(tmp_path):
    from refinery_ai.modernization.source_rules import source_objective_supported

    objective = cleanup(tmp_path)
    assert source_objective_supported(objective, 21)
    objective.transformations[0].options["methodPattern"] = "org.mockito.Mockito *(..)"
    assert not source_objective_supported(objective, 21)
    objective = cleanup(tmp_path)
    objective.transformations.pop(0)
    assert not source_objective_supported(objective, 21)


def test_adapter_emits_only_saved_mockito_pattern(tmp_path, monkeypatch):
    import yaml

    from refinery_ai.models import BuildSystem, DiscoverySnapshot, VerificationResult
    from refinery_ai.openrewrite import OpenRewriteAdapter

    seen = []

    def execute(repository, command, **kwargs):
        from pathlib import Path

        path = next(
            arg.split("=", 1)[1] for arg in command if arg.startswith("-Drewrite.configLocation=")
        )
        config = yaml.safe_load(Path(path).read_text())
        seen.extend(config["recipeList"])
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    monkeypatch.setattr("refinery_ai.openrewrite.verify", execute)
    step = cleanup(tmp_path).transformations[0]
    snapshot = DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN)
    result = OpenRewriteAdapter(frozenset({step.recipe})).run(
        snapshot, step.recipe, apply=True, options=step.options, recipe_artifact=step.artifact
    )
    assert result.green
    assert seen == [
        {"org.openrewrite.java.UseStaticImport": {"methodPattern": "org.mockito.Mockito mock(..)"}}
    ]


@pytest.mark.parametrize(
    "mode,issue",
    [
        ("full", "stale"),
        ("full", "partial"),
        ("full", "receipt"),
        ("recommended", "receipt"),
        ("full", "unknown_method"),
    ],
)
def test_planner_cannot_bypass_deterministic_cleanup_gate(tmp_path, mode, issue):
    from refinery_ai.modernization.models import CompletionPredicate
    from refinery_ai.modernization.resolver import DestinationChoices

    current = observed(tmp_path)
    suggestion = cleanup(tmp_path)
    suggestion.id = "model-cleanup"
    suggestion.depends_on = []
    if issue == "stale":
        current.analysis[0].fingerprint = "old"
    if issue == "partial":
        current.references[-1] = reference([], completeness=0.5)
    if issue == "receipt":
        suggestion.completion = CompletionPredicate(kind="receipt", no_change_proves_satisfied=True)
        current.references[-1] = reference([])
        current.findings = {"sonarqube": []}
    if issue == "unknown_method":
        payload = json.loads(current.references[-1].detail)
        payload["findings"] = [
            dict(payload["findings"][1], message='Use a static import for "verify".')
        ]
        current.references[-1].detail = json.dumps(payload)
        current.findings = {"sonarqube": ["java:S8924"]}

    class Suggest:
        def resolve(self, request):
            return DestinationChoices(rationale="Cleanup", objectives=[suggestion])

    plan = resolve_intent(
        tmp_path,
        17,
        mode,
        Settings(),
        planner=Suggest(),
        evidence=current,
        catalog=catalog(),
        followup=mode == "full",
    )
    assert not plan.blocked_reasons
    assert not [
        o for o in plan.objectives if o.category == "source" and o.disposition == "executable"
    ]


def test_cleanup_report_requires_verified_progress_and_bounds_mockito_methods(tmp_path):
    from refinery_ai.modernization.models import ModernizationIntentPlan
    from refinery_ai.modernization.progress import ObjectiveProgress
    from refinery_ai.modernization.sonar_coverage import sonar_coverage

    current = observed(tmp_path)
    objective = cleanup(tmp_path)
    objective.depends_on = []
    plan = ModernizationIntentPlan(
        repository=tmp_path,
        source_revision="r",
        build_fingerprint="b",
        source_fingerprint="s",
        requested_jdk=21,
        evidence=list(current.references),
        objectives=[objective],
    )
    current.references = [reference([])]
    pending = [ObjectiveProgress(objective_id=objective.id, status="pending")]
    assert {row["status"] for row in sonar_coverage(plan, current, pending)} == {"needs_review"}
    green = [ObjectiveProgress(objective_id=objective.id, status="satisfied")]
    assert {row["status"] for row in sonar_coverage(plan, current, green)} == {"fixed"}
    item = dict(finding("new"), rule="java:S8924", message='Use a static import for "verify".')
    current.references = [reference([item])]
    rows = sonar_coverage(plan, current, pending)
    assert next(row for row in rows if row["fingerprint"] == "new")["status"] == "unsupported"


def test_initial_full_plan_keeps_cleanup_after_every_platform_objective(tmp_path):
    from test_java_prerequisites import Planner as BootPlanner
    from test_java_prerequisites import catalog as platform_catalog
    from test_java_prerequisites import project

    current = project(tmp_path)
    sonar = observed(tmp_path)
    current.references.append(sonar.references[-1])
    current.findings = sonar.findings
    current.analysis = [
        AnalysisAvailability(
            analyzer="sonarqube", status="completed", fingerprint=current.source_fingerprint
        )
    ]
    sources = [*platform_catalog()._sources, *catalog()._sources]
    plan = resolve_intent(
        tmp_path,
        21,
        "full",
        Settings(),
        planner=BootPlanner(),
        evidence=current,
        catalog=RecipeCatalogSession(sources),
    )
    assert not plan.blocked_reasons
    source = next(o for o in plan.objectives if o.id == "sonar-safe-cleanup")
    assert source.depends_on == [o.id for o in plan.objectives if o.category == "compatibility"]
    assert "spring-boot" in source.depends_on
