import pytest
from test_modernization_models import intent
from test_modernization_progress import evidence

from refinery_ai.config import Settings
from refinery_ai.models import MigrationRun, RunStatus
from refinery_ai.modernization.models import (
    CompletionPredicate,
    ModernizationObjective,
    TargetSelection,
    TransformationSpec,
)
from refinery_ai.modernization.runner import ModernizationRunner, ModernizationRunStore
from refinery_ai.modernization.store import IntentPlanStore
from refinery_ai.monitor.journals import JournalCatalog
from refinery_ai.planning_artifacts import MigrationPlanStore


def optional(identifier="mysql", **changes):
    values = dict(
        id=identifier,
        category="dependency",
        rationale=f"Upgrade {identifier}",
        evidence_ids=["discovery"],
        target=TargetSelection(
            component="dependency",
            group="com.example",
            artifact=identifier,
            version="8.2.0",
            evidence_ids=["discovery"],
        ),
        transformations=[TransformationSpec(recipe=f"example.{identifier}", artifact="g:a:1")],
        completion=CompletionPredicate(kind="version", component="dependency", version="8.2.0"),
    )
    values.update(changes)
    return ModernizationObjective(**values)


def setup(root, objectives, *, java="21", final=True):
    plan = intent(root)
    plan.objectives[0].required = True
    plan.objectives.extend(objectives)
    plan.targets.extend(o.target for o in objectives if o.target)
    IntentPlanStore(root).save(plan)
    observed = evidence(root, java=java)
    observed.inventory = [
        {"group": "com.example", "artifact": o.id, "version": "9.7.0"} for o in objectives
    ]
    calls, verified = [], []

    def migrate(child):
        batch = MigrationPlanStore(root).load(child)
        calls.append([s.objective_id for s in batch.steps])
        for step in batch.steps:
            if step.objective_id == "useful":
                next(d for d in observed.inventory if d["artifact"] == "useful")["version"] = (
                    "8.2.0"
                )
        return MigrationRun(run_id="b" * 32, plan_id=child, status=RunStatus.COMPLETED)

    def verify():
        verified.append(True)
        return final

    runner = ModernizationRunner(
        root, Settings(), collect=lambda: observed, migrate=migrate, verify_final=verify
    )
    return plan, observed, runner, calls, verified


def test_optional_stall_is_saved_as_findings_and_resume_does_not_repeat_it(tmp_path):
    plan, observed, runner, calls, verified = setup(tmp_path, [optional()])
    result = runner.run(plan.plan_id, apply=True)
    item = next(o for o in result.objectives if o["id"] == "mysql")
    assert item["status"] == "deferred"
    assert "8.2.0" in item["target"] and "9.7.0" in item["observed"]
    assert item["title"] and item["next_action"]
    assert item["previous_run_id"] == "b" * 32
    assert (
        result.message
        == "Required objectives and final build/tests verified; optional work deferred to findings"
    )
    assert verified == [True]
    assert calls == [["mysql"]]
    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    report = catalog.findings(plan.plan_id, 0)
    assert next(o for o in report.objectives if o["id"] == "mysql") == item
    resumed = ModernizationRunner(
        tmp_path,
        Settings(),
        collect=lambda: observed,
        migrate=lambda _: pytest.fail("Deferred work repeated"),
        verify_final=lambda: True,
    )
    assert resumed.run(plan.plan_id, apply=True).objectives[-1]["status"] == "deferred"
    observed.inventory[0]["version"] = "8.2.0"
    assert resumed.run(plan.plan_id, apply=True).status == "completed"


def test_independent_work_beyond_repeated_batch_continues(tmp_path):
    plan, _, runner, calls, verified = setup(
        tmp_path, [*[optional(f"stuck{i}") for i in range(13)], optional("useful")]
    )
    result = runner.run(plan.plan_id, apply=True)
    assert calls[-1] == ["useful"]
    assert len(calls) == 2
    assert sum(o["status"] == "deferred" for o in result.objectives) == 13
    assert result.objectives[-1]["status"] == "satisfied"
    assert verified == [True]


@pytest.mark.parametrize("kind", ["required", "prerequisite", "compatibility", "partial"])
def test_stalled_required_or_prerequisite_work_is_never_deferred(tmp_path, kind):
    stalled = optional()
    objectives = [stalled]
    if kind == "required":
        stalled.required = True
    if kind == "compatibility":
        stalled.category = "compatibility"
    if kind == "prerequisite":
        objectives.extend(
            [
                optional("bridge", depends_on=["mysql"]),
                optional("required", required=True, depends_on=["bridge"]),
            ]
        )
    if kind == "partial":
        stalled.transformations = [
            TransformationSpec(recipe=f"example.Step{i}", artifact="g:a:1") for i in range(14)
        ]
    plan, _, runner, calls, verified = setup(tmp_path, objectives)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "needs_review"
    item = next(o for o in result.objectives if o["id"] == "mysql")
    assert item["status"] == "blocked"
    assert "mysql" in result.message
    assert item["next_action"]
    assert len(calls) == 1
    assert not verified


def test_required_blocker_does_not_starve_independent_optional_work(tmp_path):
    plan, _, runner, calls, verified = setup(
        tmp_path,
        [*[optional(f"required{i}", required=True) for i in range(13)], optional("useful")],
    )
    result = runner.run(plan.plan_id, apply=True)
    assert calls[-1] == ["useful"]
    assert result.objectives[-1]["status"] == "satisfied"
    assert result.status == "needs_review"
    assert not verified


def test_deferred_optional_work_does_not_hide_failing_final_tests(tmp_path):
    plan, _, runner, _, verified = setup(tmp_path, [optional()], final=False)
    result = runner.run(plan.plan_id, apply=True)
    assert result.message == "Final build/tests did not pass"
    assert verified == [True]
    assert result.status == "needs_review"


def test_changed_definition_is_not_silently_deferred(tmp_path):
    from refinery_ai.modernization.progress import check_objectives
    from refinery_ai.modernization.stalled import apply_stalled_objectives

    plan, observed, runner, _, _ = setup(tmp_path, [optional()])
    runner.run(plan.plan_id, apply=True)
    progress = ModernizationRunStore(tmp_path, Settings().state_directory, plan.plan_id).load()
    changed = plan.model_copy(deep=True)
    changed.objectives[-1].target.version = "10.0.0"
    checked = check_objectives(changed, observed, [])
    apply_stalled_objectives(changed, progress, checked)
    assert checked[-1].status == "pending"
    assert "mysql" not in progress.stalled_objectives


def test_deferred_work_cannot_hide_missing_fresh_analyzer_evidence(tmp_path):
    from refinery_ai.modernization.models import AnalysisAvailability

    objective = optional(
        completion=CompletionPredicate(
            kind="finding", analyzer="dependencies", finding_ids=["CVE-test"]
        )
    )
    plan, observed, runner, calls, verified = setup(tmp_path, [objective])
    observed.analysis = [AnalysisAvailability(analyzer="dependencies", status="completed")]
    observed.findings = {"dependencies": ["CVE-test"]}
    assert runner.run(plan.plan_id, apply=True).objectives[-1]["status"] == "deferred"
    observed.analysis = []
    result = runner.run(plan.plan_id, apply=True)
    assert result.objectives[-1]["status"] == "blocked"
    assert "analyzer evidence is unavailable" in result.objectives[-1]["reason"]
    assert result.message != (
        "Required objectives and final build/tests verified; optional work deferred to findings"
    )
    assert len(verified) == 1
    assert calls == [["mysql"]]
