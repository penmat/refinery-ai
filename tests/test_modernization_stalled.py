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
    events = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id).events
    assert [(e.phase, e.lifecycle) for e in events if e.lifecycle != "progress"][-3:] == [
        ("verify", "started"),
        ("verify", "failed"),
        ("run", "completed"),
    ]
    assert events[-2].failure_reason == result.message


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


def test_stalled_peers_do_not_repeat_when_batch_members_change(tmp_path):
    plan, observed, runner, calls, verified = setup(
        tmp_path,
        [*[optional(f"stuck{i}") for i in range(12)], *[optional(f"useful{i}") for i in range(3)]],
    )
    original = runner.migrate_override

    def migrate(child):
        result = original(child)
        for name in calls[-1]:
            if name.startswith("useful"):
                next(d for d in observed.inventory if d["artifact"] == name)["version"] = "8.2.0"
        return result

    runner.migrate_override = migrate
    result = runner.run(plan.plan_id, apply=True, max_cycles=3)
    assert all(sum(name in batch for batch in calls) == 1 for name in calls[0])
    assert sum(o["status"] == "deferred" for o in result.objectives) == 12
    assert verified == [True]


def test_satisfied_intermediate_does_not_hide_required_transitive_prerequisite(tmp_path):
    plan, observed, runner, calls, _ = setup(
        tmp_path,
        [
            optional(),
            optional("bridge", depends_on=["mysql"]),
            optional("required", required=True, depends_on=["bridge"]),
        ],
    )
    observed.inventory[1]["version"] = "8.2.0"
    result = runner.run(plan.plan_id, apply=True)
    assert calls == [["mysql"]]
    assert result.objectives[1]["status"] == "blocked"
    assert "required" in result.objectives[1]["reason"]


def test_duplicate_transformation_occurrences_cannot_hide_partial_attempt(tmp_path):
    steps = [TransformationSpec(recipe=f"example.Step{i}", artifact="g:a:1") for i in range(13)]
    plan, _, runner, _, verified = setup(tmp_path, [optional(transformations=[*steps, steps[0]])])
    result = runner.run(plan.plan_id, apply=True)
    assert result.objectives[-1]["status"] == "blocked"
    assert not verified


def test_retired_stall_allows_a_new_attempt_after_evidence_regresses(tmp_path):
    plan, observed, runner, calls, _ = setup(tmp_path, [optional()])
    runner.run(plan.plan_id, apply=True)
    observed.inventory[0]["version"] = "8.2.0"
    assert runner.run(plan.plan_id, apply=True).status == "completed"
    observed.inventory[0]["version"] = "9.7.0"
    runner.run(plan.plan_id, apply=True)
    assert calls == [["mysql"], ["mysql"]]


def test_many_stalls_finish_with_findings_within_the_cycle_budget(tmp_path):
    plan, _, runner, calls, verified = setup(tmp_path, [optional(f"stuck{i}") for i in range(182)])
    result = runner.run(plan.plan_id, apply=True, max_cycles=14)
    assert len(calls) == 14
    assert sum(o["status"] == "deferred" for o in result.objectives) == 182
    assert verified == [True]


@pytest.mark.parametrize("count", [1, 14])
def test_verified_source_work_with_remaining_rule_is_deferred(tmp_path, monkeypatch, count):
    from types import SimpleNamespace

    from refinery_ai.modernization.models import AnalysisAvailability

    objective = optional(
        category="source",
        target=None,
        completion=CompletionPredicate(
            kind="finding", analyzer="sonarqube", finding_ids=["java:S2095"]
        ),
        transformations=[
            TransformationSpec(recipe=f"example.Cleanup{i}", artifact="g:a:1") for i in range(count)
        ],
    )
    plan, observed, runner, calls, verified = setup(tmp_path, [objective])
    observed.analysis = [AnalysisAvailability(analyzer="sonarqube", status="completed")]
    observed.findings = {"sonarqube": ["java:S2095"]}
    receipts = []
    original = runner.migrate_override

    def migrate(child):
        result = original(child)
        for step in MigrationPlanStore(tmp_path).load(child).steps:
            receipts.append(
                SimpleNamespace(
                    recipe=step,
                    run_id=result.run_id,
                    execution=SimpleNamespace(green=True),
                    verification=SimpleNamespace(green=True),
                )
            )
        return result

    runner.migrate_override = migrate
    monkeypatch.setattr(runner, "receipts", lambda _: receipts)
    result = runner.run(plan.plan_id, apply=True)
    row = result.objectives[-1]
    assert row["status"] == "deferred"
    assert "java:S2095" in row["target"] and "java:S2095" in row["observed"]
    assert "sonarqube" in row["next_action"].lower()
    assert len(calls) == (1 if count == 1 else 2)
    assert verified == [True]


@pytest.mark.parametrize("changed", [False, True])
def test_followup_does_not_revive_identical_deferred_repair(tmp_path, monkeypatch, changed):
    from test_modernization_followups import case
    from test_modernization_supplements import repair_plan

    root, observed = case(tmp_path)
    repair = repair_plan(tmp_path)
    root.objectives.extend(repair.objectives)
    root.targets.extend(repair.targets)
    # Store this scenario as a fresh immutable root.
    root.plan_id = "withrepair"
    IntentPlanStore(tmp_path).save(root)
    calls, verified = [], []

    def resolve(original, current, identifier):
        candidate = repair_plan(tmp_path).model_copy(update={"plan_id": identifier})
        if changed:
            candidate.objectives[0].transformations[0].recipe = "example.DifferentRepair"
        return candidate

    def migrate(child):
        calls.append(child)
        return MigrationRun(run_id="b" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path,
        Settings(),
        collect=lambda: observed,
        migrate=migrate,
        verify_final=lambda: verified.append(True) or True,
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    result = runner.run(root.plan_id, apply=True)
    assert len(calls) == (2 if changed else 1)
    deferred = [o for o in result.objectives if o["status"] == "deferred"]
    assert len(deferred) == (2 if changed else 1)
    assert "CVE-test" in deferred[0]["observed"]
    assert verified == [True]


def test_resume_reads_progress_saved_before_deferrals_existed(tmp_path):
    plan, _, runner, calls, verified = setup(tmp_path, [optional()])
    runner.run(plan.plan_id, apply=True)
    store = ModernizationRunStore(tmp_path, Settings().state_directory, plan.plan_id)
    progress = store.load()
    progress.stalled_objectives = {}
    progress.last_completed_child_run_id = None
    progress.objectives[-1].status = "pending"
    store.save(progress)
    resumed = runner.run(plan.plan_id, apply=True)
    assert resumed.objectives[-1]["status"] == "deferred"
    assert calls == [["mysql"]]
    assert verified == [True, True]
