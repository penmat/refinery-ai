import contextlib
import hashlib
import json
from pathlib import Path

import pytest

from refinery_ai.migrations.execution_state import MigrationPolicy, RunManifest
from refinery_ai.models import BuildSystem, DiscoverySnapshot, PersistedMigrationPlan


def test_legacy_manifest_digest_unchanged(tmp_path):
    plan = PersistedMigrationPlan(
        plan_id="old",
        snapshot=DiscoverySnapshot(repository=tmp_path, build_system=BuildSystem.MAVEN),
    )
    legacy = plan.model_dump(mode="json")
    legacy.pop("modernization_plan_id", None)
    legacy.pop("modernization_plan_digest", None)
    manifest = RunManifest(
        run_id="r",
        repository=tmp_path,
        state_directory=Path(".refinery"),
        plan=plan,
        starting_revision="abc",
        policy=MigrationPolicy(),
        publish=True,
    )
    assert (
        manifest.plan_digest
        == hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest()
    )
    linked = plan.model_copy(
        update={"modernization_plan_id": "new", "modernization_plan_digest": "digest"}
    )
    assert manifest.model_copy(update={"plan": linked}).plan_digest != manifest.plan_digest


@pytest.mark.parametrize(
    "case",
    ["valid", "historical", "missing", "wrong_root", "unknown_digest", "tampered", "outside"],
)
def test_followup_batch_passes_real_migration_entry_validation(tmp_path, case):
    from test_modernization_models import intent
    from test_modernization_progress import evidence
    from test_modernization_supplements import repair_plan

    from refinery_ai.config import Settings
    from refinery_ai.migrations.execution_state import MigrationRequest
    from refinery_ai.migrations.runner import MigrationRunner
    from refinery_ai.modernization.batching import plan_batch
    from refinery_ai.modernization.progress import ModernizationProgress, ObjectiveProgress
    from refinery_ai.modernization.runner import ModernizationRunStore
    from refinery_ai.modernization.store import IntentPlanStore, intent_digest
    from refinery_ai.modernization.supplements import SupplementStore
    from refinery_ai.planning_artifacts import MigrationPlanStore
    from refinery_ai.workflows.migration import migration_invocation

    root = intent(tmp_path, mode="full")
    IntentPlanStore(tmp_path).save(root)
    supplements = SupplementStore(tmp_path)
    identifier = supplements.append(root, [], repair_plan(tmp_path))
    effective, _ = supplements.compose(root, [identifier])
    progress = ModernizationProgress(
        plan_id=root.plan_id,
        plan_digest=intent_digest(root),
        expected_revision="abc",
        build_fingerprint="build",
        source_fingerprint="source",
        settings_digest="settings",
        supplement_ids=[identifier],
        objectives=[ObjectiveProgress(objective_id=effective.objectives[-1].id)],
    )
    ModernizationRunStore(tmp_path, Path(".refinery"), root.plan_id).save(progress)
    batch = plan_batch(effective, progress, evidence(tmp_path), Settings())
    if case == "historical":
        progress.supplement_ids.append(
            supplements.append(root, [identifier], repair_plan(tmp_path))
        )
    elif case == "missing":
        progress.supplement_ids = []
    elif case == "wrong_root":
        progress.plan_digest = "changed"
    elif case == "tampered":
        path = tmp_path / ".refinery/modernization-supplements" / f"{identifier}.json"
        path.write_text(path.read_text().replace("Fix CVE", "Changed CVE"))
    ModernizationRunStore(tmp_path, Path(".refinery"), root.plan_id).save(progress)
    plan_store = MigrationPlanStore(tmp_path)
    if case in {"unknown_digest", "outside"}:
        path = plan_store.root / f"{batch.run_id}.json"
        payload = json.loads(path.read_text())
        if case == "unknown_digest":
            payload["modernization_plan_digest"] = "unknown"
        else:
            payload["steps"][0]["recipe"] = "example.UnapprovedRecipe"
        path.write_text(json.dumps(payload))
    runner = MigrationRunner(plan_store)
    expected = (
        contextlib.nullcontext() if case in {"valid", "historical"} else pytest.raises(ValueError)
    )
    with (
        expected,
        migration_invocation(
            runner, MigrationRequest(plan_id=batch.run_id, apply=False), standalone=True
        ) as (_, state, _),
    ):
        assert state["data"].plan.steps[0].recipe == (
            "org.openrewrite.maven.UpgradeDependencyVersion"
        )
