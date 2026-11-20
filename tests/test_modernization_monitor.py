import pytest
from test_modernization_models import intent
from test_modernization_progress import evidence

from refinery_ai.config import Settings
from refinery_ai.models import MigrationRun, RunStatus
from refinery_ai.modernization.runner import ModernizationRunner
from refinery_ai.modernization.store import IntentPlanStore
from refinery_ai.monitor.journals import JournalCatalog
from refinery_ai.monitor.recording import current_invocation


def test_mode_graph_is_discoverable_with_plans_and_child_context(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    observed = evidence(tmp_path, java="17")
    parents = []

    def migrate(child):
        parents.append(current_invocation.get())
        observed.module_versions["."]["java"] = "21"
        return MigrationRun(run_id="a" * 32, plan_id=child, status=RunStatus.COMPLETED)

    result = ModernizationRunner(
        tmp_path,
        Settings(),
        collect=lambda: observed,
        verify_final=lambda: True,
        migrate=migrate,
    ).run(plan.plan_id, apply=True)
    assert result.status == "completed"
    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    run = next(r for r in catalog.list_runs() if r.kind == "modernization")
    snapshot = catalog.snapshot(run.run_id)
    assert snapshot.topology.kind == "modernization"
    assert {"analyze", "plan", "migrate"} <= {n.id for n in snapshot.topology.nodes}
    assert run.status == "completed"
    assert parents[0] is not None
    assert parents[0].run_id == run.run_id
    planned = next(e for e in snapshot.events if e.phase == "plan" and e.lifecycle == "completed")
    assert planned.migrations[0].recipe == "example.Java21"
    child = next(e for e in snapshot.events if e.phase == "migrate" and e.lifecycle == "completed")
    assert child.child_run_id == "a" * 32
    assert child.execution_id == parents[0].execution_id


def test_failed_mode_run_is_recorded_and_resume_has_new_generation(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    calls = 0

    def collect():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("analysis failed")
        return evidence(tmp_path)

    runner = ModernizationRunner(tmp_path, Settings(), collect=collect, verify_final=lambda: True)
    with pytest.raises(RuntimeError, match="analysis failed"):
        runner.run(plan.plan_id, apply=True)
    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    run = catalog.list_runs()[0]
    assert run.status == "failed"
    runner.run(plan.plan_id, apply=True)
    snapshot = catalog.snapshot(run.run_id)
    assert snapshot.run.status == "completed"
    assert {e.generation for e in snapshot.events} == {0, 1}
    assert any(e.phase == "analyze" and e.lifecycle == "failed" for e in snapshot.events)


def test_completed_mode_run_does_not_hide_a_later_failure(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path), verify_final=lambda: True
    )
    runner.run(plan.plan_id, apply=True)
    runner.collect_override = lambda: (_ for _ in ()).throw(RuntimeError("later failure"))
    with pytest.raises(RuntimeError):
        runner.run(plan.plan_id, apply=True)
    assert (
        JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id).run.status
        == "failed"
    )


def test_blocked_destination_is_visible_without_executing_nodes(tmp_path):
    plan = intent(tmp_path, blocked_reasons=["unsupported destination"])
    IntentPlanStore(tmp_path).save(plan)
    result = ModernizationRunner(tmp_path, Settings()).run(plan.plan_id, apply=True)
    snapshot = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id)
    assert result.status == snapshot.run.status == "needs_review"
    assert not any(e.phase == "migrate" for e in snapshot.events)


def test_final_analysis_visit_keeps_discovery_summary(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    observed = evidence(tmp_path)
    observed.snapshot.java_version = "21"
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: observed, verify_final=lambda: True
    )
    runner.run(plan.plan_id, apply=True)
    snapshot = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id)
    last = [e for e in snapshot.events if e.phase == "analyze" and e.lifecycle == "completed"][-1]
    assert last.analysis.java_version == "21"


@pytest.mark.parametrize("blocked", [False, True])
def test_custom_plan_id_has_discoverable_monitor_run(tmp_path, blocked):
    plan = intent(tmp_path, plan_id="Upgrade21", blocked_reasons=["unsupported"] if blocked else [])
    IntentPlanStore(tmp_path).save(plan)
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path), verify_final=lambda: True
    )
    result = runner.run(plan.plan_id, apply=True)
    runs = JournalCatalog(tmp_path, Settings().state_directory).list_runs()
    assert len(runs) == 1
    assert runs[0].kind == "modernization"
    assert runs[0].status == result.status


def test_same_destination_cannot_open_two_monitor_writers(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    nested = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path), verify_final=lambda: True
    )

    def collect():
        with pytest.raises(RuntimeError, match="active"):
            nested.run(plan.plan_id, apply=True)
        return evidence(tmp_path)

    ModernizationRunner(tmp_path, Settings(), collect=collect, verify_final=lambda: True).run(
        plan.plan_id, apply=True
    )
    snapshot = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id)
    assert not snapshot.diagnostics
    assert {e.generation for e in snapshot.events} == {0}


def test_dangling_visit_closes_in_its_original_generation(tmp_path):
    from refinery_ai.monitor.recording import ProfileReporter

    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    reporter = ProfileReporter(tmp_path / ".refinery", plan.plan_id, "full", kind="modernization")
    reporter.emit("analyze", "started", "old")
    reporter.emit("analyze", "progress", "old", progress_message="Starting SonarQube")
    reporter.close()
    ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path), verify_final=lambda: True
    ).run(plan.plan_id, apply=True)
    events = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id).events
    assert {e.generation for e in events if e.execution_id == "old"} == {0}
    assert any(e.lifecycle == "interrupted" and e.execution_id == "old" for e in events)


def test_analysis_progress_is_visible_before_collection_returns(tmp_path):
    from refinery_ai.progress import report_progress

    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    catalog = JournalCatalog(tmp_path, Settings().state_directory)

    def collect():
        report_progress("Analyzing dependencies")
        snapshot = catalog.snapshot(plan.plan_id)
        update = snapshot.events[-1]
        assert update.lifecycle == "progress"
        assert update.progress_message == "Analyzing dependencies"
        start = next(e for e in reversed(snapshot.events) if e.lifecycle == "started")
        assert (update.phase, update.execution_id, update.generation) == (
            start.phase,
            start.execution_id,
            start.generation,
        )
        assert start.phase == "analyze"
        return evidence(tmp_path)

    result = ModernizationRunner(
        tmp_path, Settings(), collect=collect, verify_final=lambda: True
    ).run(plan.plan_id, apply=True)
    assert result.status == "completed"
    before = len(catalog.snapshot(plan.plan_id).events)
    report_progress("Outside graph")
    assert len(catalog.snapshot(plan.plan_id).events) == before
