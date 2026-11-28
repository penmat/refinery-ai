from contextlib import nullcontext
from dataclasses import replace

import pytest
from test_sonarqube import sonar_options

from refinery_ai.assessment.models import AnalyzerStatus
from refinery_ai.discovery import discover
from refinery_ai.inspectors.sonarqube.inspector import SonarQubeAnalyzer
from refinery_ai.inspectors.sonarqube.models import SonarQubeError, SonarServer
from refinery_ai.progress import capture_progress


@pytest.fixture
def sonar(tmp_path):
    class Harness:
        starts = 0
        stops = 0
        readiness = 0
        bootstraps = 0
        scans = 0
        alive = True
        fail_ready = False
        fail_scan = False
        fail_cleanup = False

        def __init__(self):
            self.contexts = []

        def analyze(self, options=None):
            return SonarQubeAnalyzer(
                f"assessment-{self.scans}",
                options or sonar_options(),
                container_type=Container,
                client_type=Client,
                scanner=Scanner(),
            ).analyze(tmp_path, discover(tmp_path))

    harness = Harness()

    class Container:
        def __init__(self, name, options):
            self.options = options

        def __enter__(self):
            harness.starts += 1
            return SonarServer(f"owned-{harness.starts}", "http://local", "image", "digest")

        def __exit__(self, *args):
            if not self.options.keep:
                harness.stops += 1
                if harness.fail_cleanup:
                    raise SonarQubeError("cleanup failed")

        def running(self):
            return harness.alive

    class Client:
        def __init__(self, url, token=None):
            pass

        def wait_ready(self, *args, **kwargs):
            harness.readiness += 1
            if harness.fail_ready:
                raise SonarQubeError("startup failed")

        def change_admin_password(self, password):
            harness.bootstraps += 1

        def generate_token(self, *args):
            return "private-test-token"

        def server_version(self):
            return "test-version"

        def wait_for_task(self, task_id, *args):
            return f"analysis-{task_id}"

        def measures(self, *args):
            return {"ncloc": str(harness.scans)}

        def issues(self, *args):
            return []

        def quality_profiles(self, *args):
            return []

    class Scanner:
        def scan(self, context, snapshot):
            harness.scans += 1
            harness.contexts.append(context)
            if harness.fail_scan:
                raise SonarQubeError("scan failed")
            return str(harness.scans), {}

    return harness


def test_distinct_analyzers_reuse_server_but_return_fresh_results(sonar):
    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    messages = []
    with capture_progress(messages.append), sonarqube_run_session():
        first = sonar.analyze()
        second = sonar.analyze()
        assert first.status == second.status == AnalyzerStatus.COMPLETED
        assert (sonar.starts, sonar.readiness, sonar.bootstraps, sonar.scans, sonar.stops) == (
            1,
            1,
            1,
            2,
            0,
        )
        assert first.metrics["analysisId"] == "analysis-1"
        assert second.metrics["analysisId"] == "analysis-2"
        assert first.metrics["ncloc"] == 1
        assert second.metrics["ncloc"] == 2
        assert sonar.contexts[0].token == sonar.contexts[1].token
        assert "private-test-token" not in first.model_dump_json() + second.model_dump_json()
    assert sonar.stops == 1
    assert messages.count("Starting SonarQube") == 1
    assert messages.count("Reusing SonarQube") == 1
    assert messages.count("Scanning with SonarQube") == 2
    assert "private-test-token" not in repr(messages)


def test_standalone_assessments_keep_independent_lifetimes(sonar):
    assert sonar.analyze().status == AnalyzerStatus.COMPLETED
    assert sonar.analyze().status == AnalyzerStatus.COMPLETED
    assert (sonar.starts, sonar.stops, sonar.bootstraps) == (2, 2, 2)


@pytest.mark.parametrize("error", [None, RuntimeError, KeyboardInterrupt])
def test_session_cleans_up_on_every_exit(sonar, error):
    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    with nullcontext() if error is None else pytest.raises(error), sonarqube_run_session():
        sonar.analyze()
        if error:
            raise error("stop run")
    assert sonar.stops == 1
    sonar.analyze()
    assert (sonar.starts, sonar.stops) == (2, 2)


def test_failed_startup_closes_container_and_allows_later_attempt(sonar):
    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    with sonarqube_run_session():
        sonar.fail_ready = True
        assert sonar.analyze().status == AnalyzerStatus.FAILED
        assert sonar.stops == 1
        sonar.fail_ready = False
        assert sonar.analyze().status == AnalyzerStatus.COMPLETED
        assert sonar.stops == 1
    assert sonar.stops == 2


def test_failed_scan_does_not_return_old_results_or_discard_server(sonar):
    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    with sonarqube_run_session():
        sonar.analyze()
        sonar.fail_scan = True
        result = sonar.analyze()
        assert result.status == AnalyzerStatus.FAILED
        assert not result.metrics
        sonar.fail_scan = False
        assert sonar.analyze().metrics["analysisId"] == "analysis-3"
        assert sonar.starts == 1
    assert sonar.stops == 1


def test_stopped_server_and_changed_configuration_are_not_silently_reused(sonar):
    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    with sonarqube_run_session():
        sonar.analyze()
        changed = sonar.analyze(replace(sonar_options(), image="another-image"))
        assert changed.status == AnalyzerStatus.FAILED
        sonar.alive = False
        stopped = sonar.analyze()
        assert stopped.status == AnalyzerStatus.UNAVAILABLE
        assert not stopped.metrics
        assert sonar.scans == 1
    assert (sonar.starts, sonar.stops) == (1, 1)


def test_sessions_are_lazy_and_nested_runs_are_isolated(sonar):
    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    with sonarqube_run_session():
        pass
    assert sonar.starts == 0
    with sonarqube_run_session():
        sonar.analyze()
        with sonarqube_run_session():
            sonar.analyze()
        assert (sonar.starts, sonar.stops) == (2, 1)
        sonar.analyze()
        assert sonar.starts == 2
    assert sonar.stops == 2


def test_explicit_keep_is_preserved(sonar):
    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    with sonarqube_run_session():
        result = sonar.analyze(replace(sonar_options(), keep_container=True))
        assert result.status == AnalyzerStatus.COMPLETED
        assert result.diagnostics
    assert sonar.stops == 0


@pytest.mark.parametrize("failure", [None, RuntimeError, KeyboardInterrupt])
def test_modernization_graph_owns_one_server_and_resumes_with_a_new_one(
    tmp_path, monkeypatch, sonar, failure
):
    from test_modernization_models import intent
    from test_modernization_monitor import complete_full_evidence

    from refinery_ai.config import Settings
    from refinery_ai.models import MigrationRun, RunStatus
    from refinery_ai.modernization.runner import ModernizationRunner
    from refinery_ai.modernization.store import IntentPlanStore
    from refinery_ai.monitor.journals import JournalCatalog

    observed = complete_full_evidence(tmp_path, java="17")
    collections = []

    def collect():
        result = sonar.analyze()
        assert result.status == AnalyzerStatus.COMPLETED
        assert sonar.stops == (1 if resumed else 0)
        collections.append(result.metrics["analysisId"])
        return observed

    def resolve(repository, target_java, mode, settings, **kwargs):
        plan = intent(tmp_path, plan_id=kwargs["plan_id"], mode=mode)
        plan.evidence.extend(observed.references)
        IntentPlanStore(tmp_path).save(plan)
        return plan

    def migrate(child):
        if failure and not resumed:
            raise failure("migration stopped")
        observed.module_versions["."]["java"] = "21"
        return MigrationRun(run_id="c" * 32, plan_id=child, status=RunStatus.COMPLETED)

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    resumed = False
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=collect, migrate=migrate, verify_final=lambda: True
    )
    with nullcontext() if failure is None else pytest.raises(failure):
        result = runner.run_new(target_java=21, mode="full", apply=True)
        assert result.status == "completed"
    assert (sonar.starts, sonar.stops, sonar.bootstraps) == (1, 1, 1)
    assert len(set(collections)) == len(collections)
    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    plan_id = catalog.list_runs()[0].run_id
    resumed = True
    assert runner.run(plan_id, apply=True).status == "completed"
    assert (sonar.starts, sonar.stops, sonar.bootstraps) == (2, 2, 2)
    messages = [e.progress_message for e in catalog.snapshot(plan_id).events]
    assert messages.count("Starting SonarQube") == 2
    assert "Reusing SonarQube" in messages


def test_cleanup_failure_does_not_leave_a_completed_monitor_run(tmp_path, monkeypatch, sonar):
    from test_modernization_models import intent
    from test_modernization_progress import evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.runner import ModernizationRunner
    from refinery_ai.modernization.store import IntentPlanStore
    from refinery_ai.monitor.journals import JournalCatalog

    def collect():
        assert sonar.analyze().status == AnalyzerStatus.COMPLETED
        return evidence(tmp_path)

    def resolve(repository, target_java, mode, settings, **kwargs):
        plan = intent(tmp_path, plan_id=kwargs["plan_id"], mode=mode)
        IntentPlanStore(tmp_path).save(plan)
        return plan

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    sonar.fail_cleanup = True
    runner = ModernizationRunner(tmp_path, Settings(), collect=collect, verify_final=lambda: True)
    with pytest.raises(SonarQubeError, match="cleanup failed"):
        runner.run_new(target_java=21, mode="full", apply=True)
    catalog = JournalCatalog(tmp_path, Settings().state_directory)
    assert catalog.list_runs()[0].status == "failed"


def test_late_copied_context_cannot_restart_a_closed_session(sonar):
    from contextvars import copy_context

    from refinery_ai.inspectors.sonarqube.session import sonarqube_run_session

    with sonarqube_run_session():
        delayed = copy_context()
        sonar.analyze()
    assert delayed.run(sonar.analyze).status == AnalyzerStatus.FAILED
    assert (sonar.starts, sonar.stops) == (1, 1)
