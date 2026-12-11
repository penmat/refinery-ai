import json

import pytest
from test_modernization_models import intent
from test_modernization_progress import evidence
from test_modernization_supplements import repair_plan

from refinery_ai.config import Settings
from refinery_ai.models import MigrationRun, RunStatus
from refinery_ai.modernization.models import AnalysisAvailability, EvidenceReference
from refinery_ai.modernization.runner import ModernizationRunner, ModernizationRunStore
from refinery_ai.modernization.store import IntentPlanStore, intent_digest


def case(root):
    plan = intent(root, mode="full")
    sonar = EvidenceReference(
        id="sonarqube",
        source="sonarqube",
        detail=json.dumps(
            {
                "analyzer": "sonarqube",
                "status": "completed",
                "completeness": 1,
                "findings": [],
            }
        ),
    )
    plan.evidence.append(sonar)
    current = evidence(root)
    current.references = [sonar]
    current.analysis = [
        AnalysisAvailability(analyzer="dependencies", status="completed", fingerprint="build"),
        AnalysisAvailability(analyzer="sonarqube", status="completed", fingerprint="source"),
    ]
    current.vulnerabilities = {"pkg:maven/g/a@1.0": [{"id": "CVE-test"}]}
    current.findings = {"dependencies": ["CVE-test"], "sonarqube": []}
    current.inventory = [{"group": "g", "artifact": "a", "version": "1.0"}]
    IntentPlanStore(root).save(plan)
    return plan, current


def test_full_run_plans_remaining_security_and_preserves_original(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    digest = intent_digest(plan)
    calls = []

    def resolve(original, observed, plan_id):
        calls.append(plan_id)
        return repair_plan(tmp_path).model_copy(update={"plan_id": plan_id})

    def migrate(child):
        current.inventory[0]["version"] = "2.0"
        current.vulnerabilities = {"pkg:maven/g/a@2.0": []}
        current.findings["dependencies"] = []
        return MigrationRun(run_id="a" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True, migrate=migrate
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert result.cycles == 1
    assert len(calls) == 1
    assert result.followup_plans == calls
    assert result.objectives[-1]["status"] == "satisfied"
    assert intent_digest(IntentPlanStore(tmp_path).load(plan.plan_id)) == digest


def test_final_coverage_is_recorded_on_final_assessment(tmp_path, monkeypatch):
    from refinery_ai.assessment.engine import AssessmentEngine
    from refinery_ai.monitor.journals import JournalCatalog
    from refinery_ai.monitor.models import AssessmentScore
    from refinery_ai.monitor.recording import modernization_monitor_id
    from refinery_ai.test_coverage import InitialTestCoverage

    plan, current = case(tmp_path)
    current.vulnerabilities = {}
    current.findings["dependencies"] = []
    current.assessment_score = AssessmentScore.from_assessment(AssessmentEngine().assess(tmp_path))
    reading = InitialTestCoverage(status="available", line_percent=88.4, branch_percent=71.1)
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current.model_copy(deep=True)
    )
    monkeypatch.setattr(runner, "verify_final", lambda intent: (True, reading))

    runner.run(plan.plan_id, apply=True)

    snapshot = JournalCatalog(tmp_path, Settings().state_directory).snapshot(
        modernization_monitor_id(plan.plan_id)
    )
    assert ("analyze", "verify") in {(e.source, e.target) for e in snapshot.topology.edges}
    assert [(e.phase, e.lifecycle) for e in snapshot.events if e.lifecycle != "progress"] == [
        ("analyze", "started"),
        ("analyze", "completed"),
        ("verify", "started"),
        ("verify", "completed"),
        ("run", "completed"),
    ]
    final = snapshot.events[-2]
    assert final.analysis
    assert final.analysis.assessment_score
    assert final.analysis.assessment_score.test_coverage == reading


def test_unsupported_unchanged_findings_do_not_replan_on_resume(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    calls = []

    def resolve(original, observed, plan_id):
        calls.append(plan_id)
        return intent(tmp_path, mode="full", plan_id=plan_id, objectives=[], targets=[])

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    first = runner.run(plan.plan_id, apply=True)
    second = runner.run(plan.plan_id, apply=True)
    assert first.status == second.status == "needs_review"
    assert len(calls) == 1
    assert first.cycles == second.cycles == 0
    assert any("CVE-test" in s for s in second.limitations)


def test_resume_reuses_supplement_and_pending_child(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    calls = []

    def resolve(original, observed, plan_id):
        calls.append(plan_id)
        return repair_plan(tmp_path).model_copy(update={"plan_id": plan_id})

    children = []

    def migrate(child):
        children.append(child)
        if len(children) == 1:
            raise RuntimeError("interrupted")
        current.inventory[0]["version"] = "2.0"
        current.vulnerabilities = {"pkg:maven/g/a@2.0": []}
        current.findings["dependencies"] = []
        return MigrationRun(run_id="b" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True, migrate=migrate
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    with pytest.raises(RuntimeError, match="interrupted"):
        runner.run(plan.plan_id, apply=True)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert len(calls) == 1
    assert children[0] == children[1]


def test_partial_scan_never_authorizes_followup(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    current.analysis[0].status = "partial"
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True
    )
    monkeypatch.setattr(runner, "resolve_followup", lambda *args: pytest.fail("incomplete scan"))
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "needs_review"
    assert result.cycles == 0


def test_followup_attempts_are_bounded_when_findings_keep_changing(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    calls = []

    def resolve(original, observed, plan_id):
        calls.append(plan_id)
        repair = repair_plan(tmp_path).model_copy(update={"plan_id": plan_id})
        repair.objectives[0].completion.finding_ids = list(observed.findings["dependencies"])
        return repair

    def migrate(child):
        current.inventory[0]["version"] = "2.0"
        name = f"CVE-next-{len(calls)}"
        current.vulnerabilities = {"pkg:maven/g/a@2.0": [{"id": name}]}
        current.findings["dependencies"] = [name]
        return MigrationRun(run_id="a" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True, migrate=migrate
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "needs_review"
    assert len(calls) == 3
    assert result.cycles == 3
    assert len(result.followup_plans) == 3


def test_resume_reuses_plan_saved_before_planner_interruption(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    calls = []

    def resolve(original, observed, plan_id):
        calls.append(plan_id)
        repair = repair_plan(tmp_path).model_copy(update={"plan_id": plan_id})
        IntentPlanStore(tmp_path).save(repair)
        raise KeyboardInterrupt("after plan save")

    def migrate(child):
        current.inventory[0]["version"] = "2.0"
        current.vulnerabilities = {"pkg:maven/g/a@2.0": []}
        current.findings["dependencies"] = []
        return MigrationRun(run_id="e" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True, migrate=migrate
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    with pytest.raises(KeyboardInterrupt):
        runner.run(plan.plan_id, apply=True)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert len(calls) == 1
    assert result.followup_plans == calls


def test_incomplete_source_report_never_authorizes_followup(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    report = json.loads(current.references[0].detail)
    report["completeness"] = 0.5
    current.references[0] = current.references[0].model_copy(update={"detail": json.dumps(report)})
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True
    )
    monkeypatch.setattr(
        runner, "resolve_followup", lambda *args: pytest.fail("incomplete source scan")
    )
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "needs_review"
    assert result.cycles == 0


@pytest.mark.parametrize("missing", ["availability", "detail"])
def test_missing_sonar_evidence_cannot_authorize_followup(tmp_path, monkeypatch, missing):
    plan, current = case(tmp_path)
    if missing == "availability":
        current.analysis = [a for a in current.analysis if a.analyzer != "sonarqube"]
    else:
        current.references = []
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True
    )
    monkeypatch.setattr(
        runner, "resolve_followup", lambda *args: pytest.fail("missing Sonar evidence")
    )
    assert runner.run(plan.plan_id, apply=True).status == "needs_review"


def test_new_finding_from_final_scan_gets_followup(tmp_path, monkeypatch):
    plan, current = case(tmp_path)
    current.vulnerabilities = {}
    current.findings["dependencies"] = []
    collected = []
    planned = []

    def collect():
        collected.append(True)
        if len(collected) == 2:
            current.vulnerabilities = {"pkg:maven/g/a@1.0": [{"id": "CVE-test"}]}
            current.findings["dependencies"] = ["CVE-test"]
        return current

    def resolve(root, observed, plan_id):
        planned.append(plan_id)
        return repair_plan(tmp_path).model_copy(update={"plan_id": plan_id})

    def migrate(child):
        current.vulnerabilities = {"pkg:maven/g/a@2.0": []}
        current.findings["dependencies"] = []
        current.inventory[0]["version"] = "2.0"
        return MigrationRun(run_id="a" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=collect, migrate=migrate, verify_final=lambda: True
    )
    monkeypatch.setattr(runner, "resolve_followup", resolve)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert len(planned) == 1


def test_unowned_pending_child_is_rejected_before_dispatch(tmp_path, monkeypatch):
    from refinery_ai.modernization.batching import plan_batch
    from refinery_ai.modernization.progress import check_objectives

    plan, current = case(tmp_path)
    current.module_versions["."]["java"] = "17"
    runner = ModernizationRunner(
        tmp_path,
        Settings(),
        collect=lambda: current,
        migrate=lambda child: pytest.fail("unowned child was dispatched"),
    )
    store = ModernizationRunStore(tmp_path, Settings().state_directory, plan.plan_id)
    progress = runner.prepare_execution(plan, store)
    other = intent(tmp_path)
    other_progress = runner.prepare_execution(
        other, ModernizationRunStore(tmp_path, Settings().state_directory, other.plan_id)
    )
    other_progress.objectives = check_objectives(other, current, [])
    unrelated = plan_batch(other, other_progress, current, Settings())
    progress.child_ids = [unrelated.run_id]
    progress.pending_child = unrelated.run_id
    store.save(progress)
    with pytest.raises(ValueError, match=r"owner|destination|pending"):
        runner.run(plan.plan_id, apply=True)


def test_blocked_full_plan_retains_original_sonar_findings(tmp_path):
    plan, _observed = case(tmp_path)
    item = {
        "fingerprint": "issue",
        "analyzer": "sonarqube",
        "rule": "java:S106",
        "message": "Logging",
        "severity": "medium",
    }
    report = json.loads(plan.evidence[-1].detail)
    report["findings"] = [item]
    plan.evidence[-1].detail = json.dumps(report)
    plan.plan_id = "blocked"
    plan.blocked_reasons = ["unsupported destination"]
    IntentPlanStore(tmp_path).save(plan)
    result = ModernizationRunner(tmp_path, Settings()).run(plan.plan_id, apply=True)
    assert any(
        f["fingerprint"] == "issue" and f["status"] == "needs_review" for f in result.findings
    )


@pytest.mark.parametrize("kind,rule", [("receipt", "java:S6126"), ("finding", "java:S106")])
def test_followup_does_not_schedule_unrelated_source_cleanup(tmp_path, kind, rule):
    from test_modernization_sonar_coverage import objective

    from refinery_ai.modernization.followup import select_repairs
    from refinery_ai.modernization.models import CompletionPredicate

    source = objective(
        completion=CompletionPredicate(kind=kind, analyzer="sonarqube", finding_ids=[rule])
    )
    plan = intent(tmp_path, mode="full", objectives=[source], targets=[])
    assert select_repairs(plan).objectives == []


def test_pending_child_file_identity_must_match_before_dispatch(tmp_path):
    from refinery_ai.modernization.batching import plan_batch
    from refinery_ai.modernization.progress import check_objectives

    plan, current = case(tmp_path)
    current.module_versions["."]["java"] = "17"
    runner = ModernizationRunner(tmp_path, Settings())
    store = ModernizationRunStore(tmp_path, Settings().state_directory, plan.plan_id)
    progress = runner.prepare_execution(plan, store)
    progress.objectives = check_objectives(plan, current, [])
    batch = plan_batch(plan, progress, current, Settings())
    progress.pending_child = batch.run_id
    progress.child_ids = [batch.run_id]
    path = tmp_path / ".refinery/plans" / f"{batch.run_id}.json"
    payload = json.loads(path.read_text())
    payload["plan_id"] = "other"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="Pending"):
        runner.validate_pending_child(progress, batch.run_id, plan)
