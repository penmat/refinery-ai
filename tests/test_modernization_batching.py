from test_modernization_models import intent
from test_modernization_progress import evidence

from refinery_ai.config import Settings
from refinery_ai.modernization.batching import plan_batch
from refinery_ai.modernization.models import TransformationSpec
from refinery_ai.modernization.progress import ModernizationProgress, ObjectiveProgress


def test_large_objective_is_not_truncated_or_starved(tmp_path):
    plan = intent(tmp_path)
    plan.objectives[0].transformations = [
        TransformationSpec(recipe=f"example.Step{i}", artifact="g:a:1") for i in range(15)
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
    batch = plan_batch(plan, progress, evidence(tmp_path), Settings())
    assert len(batch.plan.recommendations) == 13
    assert batch.plan.recommendations[-1].recipe == "example.Step12"


def test_java_finalizer_can_run_again_after_framework_changes(tmp_path):
    from types import SimpleNamespace

    plan = intent(tmp_path)
    progress = ModernizationProgress(
        plan_id=plan.plan_id,
        plan_digest="digest",
        expected_revision="abc",
        build_fingerprint="build",
        source_fingerprint="source",
        settings_digest="settings",
        objectives=[ObjectiveProgress(objective_id="java")],
    )
    first = plan_batch(plan, progress, evidence(tmp_path, java="17"), Settings())
    receipt = SimpleNamespace(
        recipe=first.plan.recommendations[0],
        execution=SimpleNamespace(green=True),
        verification=SimpleNamespace(green=True),
    )
    later = plan_batch(plan, progress, evidence(tmp_path, java="17"), Settings(), [receipt])
    assert len(later.plan.recommendations) == 1


def test_batch_preserves_frozen_recipe_and_rejects_substitution(tmp_path):
    import pytest

    from refinery_ai.modernization.transformations import execution_identity
    from refinery_ai.modernization.validation import validate_batch

    plan = intent(tmp_path)
    lock = {
        "original_recipe": "example.Java21",
        "active_recipe": "refinery.locked.Java21",
        "documents": [],
        "selections": [],
    }
    plan.objectives[0].transformations[0] = TransformationSpec(
        recipe="example.Java21", artifact="g:a:1", recipe_lock=lock
    )
    progress = ModernizationProgress(
        plan_id=plan.plan_id,
        plan_digest="digest",
        expected_revision="abc",
        build_fingerprint="build",
        source_fingerprint="source",
        settings_digest="settings",
        objectives=[ObjectiveProgress(objective_id="java")],
    )
    step = plan_batch(plan, progress, evidence(tmp_path), Settings()).plan.recommendations[0]
    assert step.recipe_lock == lock
    identity = execution_identity(step)
    step.recipe_lock = {**lock, "active_recipe": "changed"}
    assert execution_identity(step) != identity
    from refinery_ai.models import RecipePlan

    with pytest.raises(ValueError, match="outside"):
        validate_batch(RecipePlan(recommendations=[step]), plan)


def test_receipt_prerequisite_batches_advance_past_verified_steps(tmp_path):
    from types import SimpleNamespace

    from refinery_ai.modernization.models import CompletionPredicate

    plan = intent(tmp_path)
    objective = plan.objectives[0]
    objective.completion = CompletionPredicate(kind="receipt", no_change_proves_satisfied=True)
    objective.transformations = [
        TransformationSpec(recipe=f"example.Step{i}", artifact="g:a:1") for i in range(15)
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
    first = plan_batch(plan, progress, evidence(tmp_path), Settings())
    receipts = [
        SimpleNamespace(
            recipe=step,
            execution=SimpleNamespace(green=True),
            verification=SimpleNamespace(green=True),
        )
        for step in first.plan.recommendations
    ]
    second = plan_batch(plan, progress, evidence(tmp_path), Settings(), receipts)
    assert [s.recipe for s in second.plan.recommendations] == ["example.Step13", "example.Step14"]
