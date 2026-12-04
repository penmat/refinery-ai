from copy import deepcopy

import pytest
from test_modernization_models import intent
from test_modernization_progress import evidence

from refinery_ai.config import Settings
from refinery_ai.models import RecipePlan, RecipeRecommendation
from refinery_ai.modernization.batching import plan_batch
from refinery_ai.modernization.models import TransformationSpec
from refinery_ai.modernization.progress import (
    ModernizationProgress,
    ObjectiveProgress,
    check_objectives,
)
from refinery_ai.modernization.transformations import execution_identity
from refinery_ai.modernization.validation import validate_batch


def contract():
    return {
        "schema_version": 1,
        "gaps": [
            {
                "id": "custom-policy",
                "capability": "oauth2-policy",
                "reason": "Custom flow",
                "files": ["src/Auth.java"],
                "required_checks": ["login"],
            }
        ],
        "checks": [
            {
                "id": "login",
                "command": ["python3", "-c", "assert True"],
                "capabilities": ["oauth2-policy"],
                "required": True,
                "timeout": 120,
                "java": None,
                "inputs": {},
            }
        ],
    }


def step(**extra):
    return RecipeRecommendation(
        recipe="example.Java21",
        recipe_artifact="g:a:1.0",
        objective_id="java",
        reason="Target",
        evidence=["discovery"],
        expected_benefit="Target",
        priority="high",
        confidence=1,
        **extra,
    )


def test_executable_contract_is_not_silently_discarded():
    value = step(migration_contract=contract())
    assert value.model_dump(mode="json")["migration_contract"] == contract()
    plain = step()
    assert "migration_contract" not in plain.model_dump(mode="json")
    assert execution_identity(value) != execution_identity(plain)


def test_contract_survives_batch_and_changed_checks_reject(tmp_path):
    plan = intent(tmp_path)
    plan.objectives[0].transformations = [
        TransformationSpec(
            recipe="example.Java21", artifact="g:a:1.0", migration_contract=contract()
        )
    ]
    progress = ModernizationProgress(
        plan_id=plan.plan_id,
        plan_digest="digest",
        expected_revision="abc",
        build_fingerprint="build",
        source_fingerprint="source",
        settings_digest="settings",
        objectives=[ObjectiveProgress(objective_id="java")],
    )
    result = plan_batch(plan, progress, evidence(tmp_path), Settings()).plan.recommendations[0]
    assert result.model_dump(mode="json")["migration_contract"] == contract()
    changed = result.model_dump(mode="json")
    changed["migration_contract"]["checks"][0]["command"] = ["true"]
    with pytest.raises(ValueError, match="outside"):
        validate_batch(
            RecipePlan(recommendations=[RecipeRecommendation.model_validate(changed)]), plan
        )


def test_target_version_cannot_discharge_unverified_behavior(tmp_path):
    plan = intent(tmp_path)
    plan.objectives[0].transformations = [
        TransformationSpec(
            recipe="example.Java21", artifact="g:a:1.0", migration_contract=contract()
        )
    ]
    assert check_objectives(plan, evidence(tmp_path), [])[0].status == "pending"


@pytest.mark.parametrize(
    "path", ["../Auth.java", "/etc/Auth.java", "src/../../Auth.java", "src\\Auth.java"]
)
def test_contract_rejects_unsafe_gap_paths(path):
    data = contract()
    data["gaps"][0]["files"] = [path]
    with pytest.raises(ValueError):
        step(migration_contract=data)


def test_contract_rejects_duplicate_or_optional_required_check():
    data = contract()
    data["checks"].append(deepcopy(data["checks"][0]))
    with pytest.raises(ValueError):
        step(migration_contract=data)
    data = contract()
    data["checks"][0]["required"] = False
    with pytest.raises(ValueError):
        step(migration_contract=data)


def test_missing_oracle_is_representable_but_not_faked():
    data = contract()
    data["gaps"][0]["required_checks"] = []
    data["checks"] = []
    assert step(migration_contract=data).model_dump(mode="json")["migration_contract"]["gaps"]


def test_resolver_freezes_explicit_checks_into_executable_plan(tmp_path):
    import json

    from test_modernization_resolver import Planner
    from test_modernization_resolver import evidence as resolver_evidence

    from refinery_ai.modernization.resolver import resolve_intent
    from refinery_ai.recipes.catalog import RecipeCatalogSession
    from refinery_ai.recipes.sources import RecipeSource

    root = tmp_path / "project"
    root.mkdir()
    manifest = tmp_path / "checks.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "checks": [{"id": "startup", "command": ["python3", "-c", "pass"]}],
            }
        )
    )
    catalog = RecipeCatalogSession(
        [
            RecipeSource(
                recipe="org.openrewrite.java.migrate.UpgradeBuildToJava21",
                display_name="Java",
                description="Upgrade",
                repository="openrewrite/rewrite-migrate-java",
                file_path="java21.yml",
                recipe_list=[],
                artifact="org.openrewrite.recipe:rewrite-migrate-java:3.42.1",
            )
        ]
    )
    plan = resolve_intent(
        root,
        21,
        "recommended",
        Settings(migration_verification_manifest=manifest),
        planner=Planner(),
        evidence=resolver_evidence(root),
        catalog=catalog,
    )
    assert not plan.blocked_reasons
    assert plan.objectives[0].transformations[-1].migration_contract.checks[0].id == "startup"
    manifest.write_text("corrupt")
    from refinery_ai.modernization.store import IntentPlanStore

    saved = IntentPlanStore(root).load(plan.plan_id)
    assert saved.objectives[0].transformations[-1].migration_contract.checks[0].command == [
        "python3",
        "-c",
        "pass",
    ]


def test_saved_summary_exposes_agent_work_and_verification(tmp_path):
    from refinery_ai.modernization.store import IntentPlanStore

    plan = intent(tmp_path)
    plan.objectives[0].transformations = [
        TransformationSpec(
            recipe="example.Java21", artifact="g:a:1.0", migration_contract=contract()
        )
    ]
    path = IntentPlanStore(tmp_path).save(plan)
    summary = path.with_suffix(".md").read_text()
    assert "Custom flow" in summary
    assert "login" in summary
    assert "required" in summary


def test_receipt_without_required_check_results_cannot_satisfy_target(tmp_path):
    from types import SimpleNamespace

    from refinery_ai.models import VerificationResult

    plan = intent(tmp_path)
    plan.objectives[0].transformations = [
        TransformationSpec(
            recipe="example.Java21", artifact="g:a:1.0", migration_contract=contract()
        )
    ]
    recipe = step(migration_contract=contract())
    green = VerificationResult(command=["mvn"], exit_code=0, duration_seconds=0)
    receipt = SimpleNamespace(recipe=recipe, execution=green, verification=green)
    assert check_objectives(plan, evidence(tmp_path), [receipt])[0].status == "pending"


def test_finding_absence_cannot_discharge_required_behavior_checks(tmp_path):
    from refinery_ai.modernization.models import AnalysisAvailability, CompletionPredicate

    plan = intent(tmp_path)
    objective = plan.objectives[0]
    objective.category = "security"
    objective.completion = CompletionPredicate(
        kind="finding", analyzer="dependencies", finding_ids=["CVE-test"]
    )
    objective.transformations[0].migration_contract = step(
        migration_contract=contract()
    ).migration_contract
    observed = evidence(tmp_path)
    observed.analysis = [AnalysisAvailability(analyzer="dependencies", status="completed")]
    observed.findings = {"dependencies": []}
    assert check_objectives(plan, observed, [])[0].status == "pending"


def test_batch_does_not_skip_receipt_missing_contract_outcomes(tmp_path):
    from types import SimpleNamespace

    from refinery_ai.models import VerificationResult
    from refinery_ai.modernization.models import CompletionPredicate

    plan = intent(tmp_path)
    objective = plan.objectives[0]
    objective.completion = CompletionPredicate(kind="receipt")
    objective.transformations[0].migration_contract = step(
        migration_contract=contract()
    ).migration_contract
    progress = ModernizationProgress(
        plan_id=plan.plan_id,
        plan_digest="digest",
        expected_revision="abc",
        build_fingerprint="build",
        source_fingerprint="source",
        settings_digest="settings",
        objectives=[ObjectiveProgress(objective_id="java")],
    )
    result = VerificationResult(command=["build"], exit_code=0, duration_seconds=0)
    receipt = SimpleNamespace(
        recipe=step(migration_contract=contract()), execution=result, verification=result
    )
    batch = plan_batch(plan, progress, evidence(tmp_path), Settings(), [receipt])
    assert len(batch.plan.recommendations) == 1
