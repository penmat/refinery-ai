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
    assert snapshot.events[-1].failure_reason == result.message
    assert not any(e.phase == "migrate" for e in snapshot.events)


def test_final_verify_visit_keeps_discovery_summary(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    observed = evidence(tmp_path)
    observed.snapshot.java_version = "21"
    from refinery_ai.assessment.engine import AssessmentEngine
    from refinery_ai.monitor.models import AssessmentScore

    observed.assessment_score = AssessmentScore.from_assessment(AssessmentEngine().assess(tmp_path))
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: observed, verify_final=lambda: True
    )
    runner.run(plan.plan_id, apply=True)
    snapshot = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id)
    last = next(e for e in snapshot.events if e.phase == "verify" and e.lifecycle == "completed")
    assert last.analysis.java_version == "21"
    assert last.analysis.assessment_score == observed.assessment_score
    assert last.analysis.module_versions == observed.module_versions


def complete_full_evidence(root, java="21"):
    import json

    from refinery_ai.modernization.models import AnalysisAvailability, EvidenceReference

    observed = evidence(root, java=java)
    observed.analysis = [
        AnalysisAvailability(analyzer="dependencies", status="completed", fingerprint="build"),
        AnalysisAvailability(analyzer="sonarqube", status="completed", fingerprint="source"),
    ]
    observed.references = [
        EvidenceReference(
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
    ]
    return observed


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


def test_collection_progress_is_visible_in_analyze_and_verify(tmp_path):
    from refinery_ai.progress import report_progress

    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    catalog = JournalCatalog(tmp_path, Settings().state_directory)

    phases = []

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
        phases.append(start.phase)
        return evidence(tmp_path)

    result = ModernizationRunner(
        tmp_path, Settings(), collect=collect, verify_final=lambda: True
    ).run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert phases == ["analyze", "verify"]
    before = len(catalog.snapshot(plan.plan_id).events)
    report_progress("Outside graph")
    assert len(catalog.snapshot(plan.plan_id).events) == before


@pytest.mark.parametrize("blocked", [False, True])
def test_new_request_is_monitored_before_destination_exists(tmp_path, monkeypatch, blocked):
    from refinery_ai.monitor.recording import journal_usage
    from refinery_ai.progress import report_progress

    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    observed = complete_full_evidence(tmp_path, java="17")
    calls = []

    def collect():
        calls.append("analyze")
        report_progress("Analyzing dependencies")
        report_progress("Starting SonarQube")
        runs = catalog.list_runs()
        assert len(runs) == 1
        snapshot = catalog.snapshot(runs[0].run_id)
        if "migrate" not in calls:
            assert snapshot.events[-1].phase == "analyze"
        assert snapshot.events[-1].progress_message == "Starting SonarQube"
        if len(calls) == 1:
            assert not list((tmp_path / ".refinery/modernization-plans").glob("*.json"))
        return observed

    def resolve(repository, target_java, mode, settings, **kwargs):
        calls.append("resolve")
        assert kwargs["evidence"] is observed
        run_id = catalog.list_runs()[0].run_id
        assert kwargs["plan_id"] == run_id
        assert catalog.snapshot(run_id).events[-1].phase == "plan"
        journal_usage(10, 5, price_usage=False)
        plan = intent(
            tmp_path, plan_id=run_id, mode=mode, blocked_reasons=["unsupported"] if blocked else []
        )
        plan.evidence.extend(observed.references)
        IntentPlanStore(tmp_path).save(plan)
        return plan

    def migrate(child):
        calls.append("migrate")
        assert current_invocation.get().run_id == catalog.list_runs()[0].run_id
        observed.module_versions["."]["java"] = "21"
        return MigrationRun(run_id="c" * 32, plan_id=child, status=RunStatus.COMPLETED)

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    result = ModernizationRunner(
        tmp_path, Settings(), collect=collect, verify_final=lambda: True, migrate=migrate
    ).run_new(target_java=21, mode="full", apply=True)
    snapshot = catalog.snapshot(result.plan_id)
    assert result.status == ("needs_review" if blocked else "completed")
    assert {n.id for n in snapshot.topology.nodes} - {"__start__", "__end__"} == {
        "analyze",
        "plan",
        "migrate",
        "verify",
    }
    assert any(e.phase == "plan" and e.lifecycle == "usage" for e in snapshot.events)
    assert calls[:2] == ["analyze", "resolve"]
    assert ("migrate" in calls) != blocked
    assert any(e.phase == "verify" for e in snapshot.events) != blocked
    if blocked:
        assert snapshot.events[-1].failure_reason == result.message
        assert (
            next(
                e for e in snapshot.events if e.phase == "plan" and e.lifecycle == "completed"
            ).failure_reason
            == result.message
        )
    assert not snapshot.diagnostics
    assert {e.generation for e in snapshot.events} == {0}


def test_initial_mode_analysis_saves_architecture_summary_before_planning(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from refinery_ai.monitor.server import create_app

    (tmp_path / "pom.xml").write_text(
        """<project><properties><java.version>21</java.version></properties>
        <dependencies><dependency><groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-web</artifactId></dependency></dependencies></project>"""
    )
    source = tmp_path / "src/main/java/example/Orders.java"
    source.parent.mkdir(parents=True)
    source.write_text(
        """package example;
import org.springframework.web.bind.annotation.*;
@RestController
class Orders {
    @GetMapping("/orders")
    String orders() { return "orders"; }
}
"""
    )
    settings = Settings(state_directory="custom-state")
    app = create_app(tmp_path, settings.state_directory, allowed_host="testserver")
    report = tmp_path / settings.state_directory / "summary.md"
    initial_report = None

    def resolve(repository, target_java, mode, settings, *, evidence, plan_id, **kwargs):
        nonlocal initial_report
        with TestClient(app) as client:
            assert client.get("/api/runs").json()["has_project_summary"] is True
            response = client.get("/api/project-summary")
            assert response.status_code == 200
            markdown = response.json()["markdown"]
            assert "# Project Architecture Summary" in markdown
            assert "GET /orders" in markdown
            assert "## Modernization posture" in markdown
            assert "codegraph:" not in markdown
        initial_report = report.stat().st_mtime_ns
        plan = intent(
            repository,
            plan_id=plan_id,
            mode=mode,
            source_revision=evidence.revision,
            build_fingerprint=evidence.build_fingerprint,
            source_fingerprint=evidence.source_fingerprint,
        )
        IntentPlanStore(repository, settings.state_directory).save(plan)
        return plan

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    runner = ModernizationRunner(tmp_path, settings, verify_final=lambda: True)
    result = runner.run_new(target_java=21, mode="minimal", apply=True)

    assert result.status == "completed"
    assert report.stat().st_mtime_ns == initial_report
    assert runner.run(result.plan_id, apply=True).status == "completed"
    assert report.stat().st_mtime_ns == initial_report


@pytest.mark.parametrize("phase", ["analyze", "plan"])
@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_initial_failure_remains_visible(tmp_path, monkeypatch, phase, error):
    def fail(*args, **kwargs):
        raise error("initial failure")

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", fail)
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=fail if phase == "analyze" else lambda: evidence(tmp_path)
    )
    with pytest.raises(error):
        runner.run_new(target_java=21, mode="full", apply=True)
    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    snapshot = catalog.snapshot(catalog.list_runs()[0].run_id)
    event = snapshot.events[-1]
    assert event.phase == phase
    assert event.lifecycle == ("cancelled" if error is KeyboardInterrupt else "failed")
    assert not any(e.phase == "migrate" for e in snapshot.events)


def test_saved_destination_resumes_after_initial_execution_analysis_fails(tmp_path, monkeypatch):
    calls = 0

    def collect():
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("verification analysis failed")
        return complete_full_evidence(tmp_path)

    def resolve(repository, target_java, mode, settings, **kwargs):
        plan = intent(tmp_path, plan_id=kwargs["plan_id"], mode=mode)
        plan.evidence.extend(kwargs["evidence"].references)
        IntentPlanStore(tmp_path).save(plan)
        return plan

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    runner = ModernizationRunner(tmp_path, Settings(), collect=collect, verify_final=lambda: True)
    with pytest.raises(RuntimeError, match="verification analysis failed"):
        runner.run_new(target_java=21, mode="full", apply=True)
    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    plan_id = catalog.list_runs()[0].run_id
    assert IntentPlanStore(tmp_path).load(plan_id).plan_id == plan_id
    result = runner.run(plan_id, apply=True)
    assert result.status == "completed"
    assert {e.generation for e in catalog.snapshot(plan_id).events} == {0, 1}


@pytest.mark.parametrize(
    "arguments",
    [
        dict(apply=False),
        dict(apply=True, max_cycles=0),
        dict(apply=True, target_java=7),
        dict(apply=True, mode="other"),
    ],
)
def test_invalid_new_request_does_not_start_analysis(tmp_path, arguments):
    def collect():
        pytest.fail("Invalid request must not collect evidence")

    options = dict(target_java=21, mode="full") | arguments
    with pytest.raises(ValueError):
        ModernizationRunner(tmp_path, Settings(), collect=collect).run_new(**options)
    assert not (tmp_path / ".refinery").exists()


def test_new_request_does_not_create_missing_repository(tmp_path):
    missing = tmp_path / "misspelled-repository"

    def collect():
        pytest.fail("Missing repository must be rejected before analysis")

    with pytest.raises(ValueError, match="directory"):
        ModernizationRunner(missing, Settings(), collect=collect).run_new(
            target_java=21, mode="full", apply=True
        )
    assert not missing.exists()


def test_migration_entry_failure_message_reaches_monitor(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)

    def migrate(child):
        raise ValueError("Modernization parent plan is blocked or changed")

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path, java="17"), migrate=migrate
    )
    with pytest.raises(ValueError, match="parent plan"):
        runner.run(plan.plan_id, apply=True)
    snapshot = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id)
    failure = next(e for e in snapshot.events if e.phase == "migrate" and e.lifecycle == "failed")
    assert failure.failure_reason == "Modernization parent plan is blocked or changed"


def test_profile_analysis_reports_mixed_modules_and_detected_boot(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    import refinery_ai.cli as cli
    from refinery_ai.assessment.engine import AssessmentEngine

    (tmp_path / "pom.xml").write_text("""<project><properties><java.version>17</java.version>
      </properties><modules><module>child</module></modules><dependencies><dependency>
      <groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId>
      </dependency></dependencies></project>""")
    (tmp_path / "child").mkdir()
    (tmp_path / "child/pom.xml").write_text(
        "<project><properties><java.version>21</java.version></properties></project>"
    )
    summaries = []

    class Runner:
        def __init__(self, *args, **kwargs):
            self.analyze = kwargs["analyze"]

        def run(self):
            summaries.append(self.analyze(False).summary)
            raise RuntimeError("captured analysis")

    monkeypatch.setattr(cli, "ProfileRunner", Runner)
    monkeypatch.setattr(cli.JdkResolver, "environment", lambda *args: {})
    monkeypatch.setattr(
        cli, "analyze_command", lambda **kwargs: AssessmentEngine().assess(tmp_path)
    )
    result = CliRunner().invoke(
        cli.app,
        ["run", "--repository", str(tmp_path), "--profile", "spring-boot-3.2-java-17", "--apply"],
    )
    assert summaries, result.output or repr(result.exception)
    assert summaries[0].module_versions == {
        ".": {"java": "17", "spring_boot": None},
        "child": {"java": "21", "spring_boot": None},
    }
    assert summaries[0].spring_boot_detected
