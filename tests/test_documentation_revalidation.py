"""Documentation handoff after a verified source-changing Java prerequisite."""

import subprocess
from pathlib import Path

import pytest
from test_modernization_documentation import plan as documentation_plan
from test_modernization_documentation import project
from test_modernization_models import intent

from refinery_ai.config import Settings
from refinery_ai.documentation_support import prepare_documentation_edits
from refinery_ai.migrations.execution_state import (
    BaselineReceipt,
    MigrationPolicy,
    PublicationIntent,
    RunManifest,
    StepReceipt,
)
from refinery_ai.migrations.run_store import MigrationRunStore
from refinery_ai.models import (
    PersistedMigrationPlan,
    RecipeRecommendation,
    RunStatus,
    StepResult,
    VerificationResult,
)
from refinery_ai.modernization.batching import plan_batch
from refinery_ai.modernization.evidence import collect_evidence
from refinery_ai.modernization.models import (
    CompletionPredicate,
    ModernizationObjective,
    TargetSelection,
)
from refinery_ai.modernization.policy import mode_policy
from refinery_ai.modernization.progress import (
    ModernizationProgress,
    ObjectiveProgress,
    check_objectives,
)
from refinery_ai.modernization.store import IntentPlanStore, intent_digest
from refinery_ai.modernization.validation import validate_batch


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def checkpoint(root, message):
    git(root, "add", "pom.xml", "src", ".gitignore")
    git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        message,
    )
    return git(root, "rev-parse", "HEAD")


def prepared(root, *, historical=False, change="getFirst()", verified=True, retag=False):
    observed = project(root)
    source = root / "src/main/java/example/Goods.java"
    source.parent.mkdir(parents=True)
    source.write_text("""package example;
import io.swagger.annotations.Api;
import java.util.List;
@Api(tags = "Goods")
class Goods {
    String first(List<String> values) { return values.get(0); }
}
""")
    git(root, "init", "-q")
    (root / ".gitignore").write_text(".refinery/\ncache/\n")
    initial = checkpoint(root, "original")
    docs = documentation_plan(root, observed)
    if historical:
        docs.documentation["provenance"].pop("source_revalidation", None)
    target = TargetSelection(component="spring_boot", version="3.5.16")
    root_plan = intent(root, mode="full", source_revision=initial)
    root_plan.targets.append(target)
    root_plan.objectives.append(
        ModernizationObjective(
            id="spring-boot",
            category="compatibility",
            rationale="Preserve documentation",
            evidence_ids=["discovery"],
            depends_on=["java"],
            target=target,
            required=True,
            transformations=[docs],
            completion=CompletionPredicate(
                kind="version", component="spring_boot", version="3.5.16"
            ),
        )
    )
    IntentPlanStore(root).save(root_plan)
    source.write_text(source.read_text().replace("get(0)", change))
    if retag:
        source.write_text(source.read_text().replace('tags = "Goods"', 'tags = "Changed"'))
    current = checkpoint(root, "Java prerequisite")
    recipe = RecipeRecommendation(
        recipe="example.Java21",
        recipe_artifact="g:a:1.0",
        objective_id="java",
        reason="Java",
        evidence=["discovery"],
        expected_benefit="Java",
        priority="high",
        confidence=1,
    )
    manifest = RunManifest(
        run_id="a" * 32,
        repository=root,
        state_directory=Path(".refinery"),
        plan=PersistedMigrationPlan(
            plan_id="prerequisite",
            snapshot=observed.snapshot,
            steps=[recipe],
            modernization_plan_id=root_plan.plan_id,
            modernization_plan_digest=intent_digest(root_plan),
        ),
        starting_revision=initial,
        policy=MigrationPolicy(),
        publish=True,
    )
    store = MigrationRunStore(root, Path(".refinery"), manifest.run_id)
    store.create(manifest)
    green = VerificationResult(
        command=["fixture-build"], exit_code=0 if verified else 1, duration_seconds=0
    )
    receipt = StepReceipt(
        run_id=manifest.run_id,
        plan_digest=manifest.plan_digest,
        step=1,
        recipe=recipe,
        base_revision=initial,
        checkpoint=current,
        generation=0,
        java=21,
        execution=green,
        verification=green,
        workspace=root,
        result=StepResult(
            step_id="step-001", status="completed", message="fixture", checkpoint=current
        ),
    )
    store.save_baseline(
        BaselineReceipt(
            revision=initial, java=17, verification=green.model_copy(update={"exit_code": 0})
        )
    )
    store.save_step(receipt)
    git(root, "update-ref", f"refs/refinery/{manifest.run_id}/step-001", current)
    store.save_publication(
        PublicationIntent(starting_revision=initial, target_revision=current, completed=True)
    )
    evidence = collect_evidence(root, mode_policy("minimal"), Settings())
    progress = ModernizationProgress(
        plan_id=root_plan.plan_id,
        plan_digest=intent_digest(root_plan),
        expected_revision=current,
        build_fingerprint=evidence.build_fingerprint,
        source_fingerprint=evidence.source_fingerprint,
        settings_digest="settings",
        objectives=[
            ObjectiveProgress(objective_id="java", status="satisfied"),
            ObjectiveProgress(objective_id="spring-boot"),
        ],
    )
    return root_plan, progress, evidence, receipt, source


def test_full_batch_revalidates_docs_after_owned_java_edit_without_mutating_root(tmp_path):
    root, progress, evidence, receipt, source = prepared(tmp_path)
    original_digest = intent_digest(root)
    report = plan_batch(root, progress, evidence, Settings(), [receipt])
    step = report.plan.recommendations[0]
    changes = prepare_documentation_edits(tmp_path, step.documentation)
    assert "values.getFirst()" in changes[source]
    assert '@Tag(name = "Goods")' in changes[source]
    assert intent_digest(root) == original_digest
    assert IntentPlanStore(tmp_path).load(root.plan_id) == root
    validate_batch(report.plan, root)
    evidence.module_versions["."]["spring_boot"] = "3.5.16"
    completed = receipt.model_copy(update={"recipe": step})
    assert check_objectives(root, evidence, [completed])[-1].status == "satisfied"


@pytest.mark.parametrize(
    "case", ["dirty", "foreign", "no_receipt", "failed", "historical", "documentation_changed"]
)
def test_documentation_revalidation_rejects_unproven_or_conflicting_changes(tmp_path, case):
    root, progress, evidence, receipt, source = prepared(
        tmp_path,
        historical=case == "historical",
        verified=case != "failed",
        retag=case == "documentation_changed",
    )
    if case in {"dirty", "foreign"}:
        source.write_text(source.read_text().replace("getFirst()", "getLast()"))
        if case == "foreign":
            evidence.revision = checkpoint(tmp_path, "outside run")
    with pytest.raises(ValueError):
        report = plan_batch(
            root, progress, evidence, Settings(), [] if case == "no_receipt" else [receipt]
        )
        prepare_documentation_edits(tmp_path, report.plan.recommendations[0].documentation)


@pytest.mark.parametrize(
    "case", ["missing_publication", "wrong_parent", "changed_version", "changed_snapshot"]
)
def test_derived_child_cannot_substitute_proof_or_frozen_documentation(tmp_path, case):
    root, progress, evidence, receipt, _ = prepared(tmp_path)
    report = plan_batch(root, progress, evidence, Settings(), [receipt])
    docs = report.plan.recommendations[0].documentation
    store = MigrationRunStore(tmp_path, Path(".refinery"), receipt.run_id)
    if case == "missing_publication":
        store.path("publication.json").unlink()
    elif case == "wrong_parent":
        from refinery_ai.migrations.run_store import atomic_json

        manifest = store.load_manifest()
        manifest.plan.modernization_plan_id = "foreign"
        atomic_json(store.path("manifest.json"), manifest)
    elif case == "changed_version":
        docs["springdoc_version"] = "2.8.18"
        docs["provenance"]["version"] = "2.8.18"
    else:
        from refinery_ai.documentation_support import convert_source

        edit = docs["sources"][0]
        edit["before"] = edit["before"].replace("getFirst()", "getLast()")
        edit["after"] = convert_source(edit["before"], version=2)
    with pytest.raises(ValueError, match="outside"):
        validate_batch(report.plan, root)


def test_derived_documentation_passes_real_child_migration_entry(tmp_path):
    from refinery_ai.migrations.execution_state import MigrationRequest
    from refinery_ai.migrations.runner import MigrationRunner
    from refinery_ai.planning_artifacts import MigrationPlanStore
    from refinery_ai.workflows.migration import migration_invocation

    root, progress, evidence, receipt, _ = prepared(tmp_path)
    report = plan_batch(root, progress, evidence, Settings(), [receipt])
    runner = MigrationRunner(MigrationPlanStore(tmp_path))
    with migration_invocation(
        runner, MigrationRequest(plan_id=report.run_id, apply=False), standalone=True
    ) as (_, state, _):
        assert "getFirst()" in state["data"].plan.steps[0].documentation["sources"][0]["before"]


@pytest.mark.parametrize(
    "rewrite_result,rewrite_ref", [(False, False), (True, False), (True, True)]
)
def test_revalidation_rejects_foreign_commit_substituted_into_receipt(
    tmp_path, rewrite_result, rewrite_ref
):
    root, progress, evidence, receipt, source = prepared(tmp_path)
    store = MigrationRunStore(tmp_path, Path(".refinery"), receipt.run_id)
    source.write_text(source.read_text().replace("getFirst()", "getLast()"))
    foreign = checkpoint(tmp_path, "foreign change after verified checkpoint")
    altered = receipt.model_copy(deep=True, update={"checkpoint": foreign})
    if rewrite_result:
        altered.result.checkpoint = foreign
    if rewrite_ref:
        git(tmp_path, "update-ref", f"refs/refinery/{receipt.run_id}/step-001", foreign)
    store.save_step(altered)
    store.save_publication(
        PublicationIntent(
            starting_revision=root.source_revision, target_revision=foreign, completed=True
        )
    )
    evidence.revision = foreign
    with pytest.raises(ValueError):
        plan_batch(root, progress, evidence, Settings(), [receipt])


@pytest.mark.parametrize(
    "case", ["missing_ref", "failed_result", "missing_baseline", "not_publishable"]
)
def test_revalidation_requires_recovery_grade_verified_checkpoint(tmp_path, case):
    from refinery_ai.migrations.run_store import atomic_json

    root, progress, evidence, receipt, _ = prepared(tmp_path)
    store = MigrationRunStore(tmp_path, Path(".refinery"), receipt.run_id)
    if case == "missing_ref":
        git(tmp_path, "update-ref", "-d", f"refs/refinery/{receipt.run_id}/step-001")
    elif case == "failed_result":
        receipt.result.status = RunStatus.FAILED
        store.save_step(receipt)
    elif case == "missing_baseline":
        store.path("baseline-receipt.json").unlink()
    else:
        manifest = store.load_manifest()
        manifest.publish = False
        atomic_json(store.path("manifest.json"), manifest)
    with pytest.raises(ValueError):
        plan_batch(root, progress, evidence, Settings(), [receipt])


def test_custom_serial_annotation_metadata_is_not_treated_as_java_marker():
    from refinery_ai.documentation_support import convert_source
    from refinery_ai.modernization.documentation_revalidation import _commutes

    before = """import io.swagger.annotations.Api;
import example.Serial;
@Api(tags = "Goods")
@Serial("old")
class Goods {}
"""
    current = before.replace('Serial("old")', 'Serial("changed")')
    assert not _commutes(
        before, convert_source(before, version=2), current, convert_source(current, version=2)
    )


def test_verified_noop_prerequisite_keeps_contiguous_source_proof(tmp_path):
    root, progress, evidence, receipt, source = prepared(tmp_path)
    original_store = MigrationRunStore(tmp_path, Path(".refinery"), receipt.run_id)
    manifest = original_store.load_manifest().model_copy(deep=True)
    manifest.run_id = "b" * 32
    manifest.starting_revision = receipt.checkpoint
    manifest.plan.plan_id = "noop"
    store = MigrationRunStore(tmp_path, Path(".refinery"), manifest.run_id)
    store.create(manifest)
    store.save_baseline(
        BaselineReceipt(revision=receipt.checkpoint, java=21, verification=receipt.verification)
    )
    noop = receipt.model_copy(
        update={
            "run_id": manifest.run_id,
            "plan_digest": manifest.plan_digest,
            "base_revision": receipt.checkpoint,
        }
    )
    store.save_step(noop)
    store.save_publication(
        PublicationIntent(
            starting_revision=receipt.checkpoint, target_revision=receipt.checkpoint, completed=True
        )
    )
    git(tmp_path, "update-ref", f"refs/refinery/{manifest.run_id}/step-001", receipt.checkpoint)
    report = plan_batch(root, progress, evidence, Settings(), [receipt, noop])
    assert (
        "getFirst()"
        in prepare_documentation_edits(tmp_path, report.plan.recommendations[0].documentation)[
            source
        ]
    )


@pytest.mark.parametrize("publication", ["missing", "incomplete", "complete"])
def test_only_published_attempts_contribute_modernization_receipts(tmp_path, publication):
    from refinery_ai.modernization.runner import ModernizationRunner

    _root, progress, _evidence, receipt, _source = prepared(tmp_path)
    progress.child_ids = ["prerequisite"]
    store = MigrationRunStore(tmp_path, Path(".refinery"), receipt.run_id)
    if publication == "missing":
        store.path("publication.json").unlink()
    elif publication == "incomplete":
        proof = store.load_publication()
        store.save_publication(proof.model_copy(update={"completed": False}))
    observed = ModernizationRunner(tmp_path, Settings()).receipts(progress)
    assert observed == ([receipt] if publication == "complete" else [])
