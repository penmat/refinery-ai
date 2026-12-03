import pytest
from test_modernization_models import intent
from test_modernization_progress import evidence

from refinery_ai.config import Settings
from refinery_ai.modernization.runner import ModernizationRunner
from refinery_ai.modernization.store import IntentPlanStore


def test_final_verification_required_even_without_changes(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path), verify_final=lambda: False
    )
    result = runner.run(plan.plan_id, apply=True)
    assert result.status != "completed"


def test_external_edits_rejected(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    changed = evidence(tmp_path)
    changed.source_fingerprint = "external"
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: changed, verify_final=lambda: True
    )
    with pytest.raises(ValueError, match="regenerate"):
        runner.run(plan.plan_id, apply=True)


def test_apply_required(tmp_path):
    runner = ModernizationRunner(tmp_path, Settings())
    with pytest.raises(ValueError, match="apply"):
        runner.run("plan", apply=False)


def test_resume_reuses_pending_child_without_resolving(tmp_path):
    from refinery_ai.models import MigrationRun, RunStatus

    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    current = evidence(tmp_path, java="17")
    calls = []

    def migrate(child):
        calls.append(child)
        if len(calls) == 1:
            raise RuntimeError("interruption")
        current.module_versions["."]["java"] = "21"
        return MigrationRun(run_id="a" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: current, verify_final=lambda: True, migrate=migrate
    )
    with pytest.raises(RuntimeError, match="interruption"):
        runner.run(plan.plan_id, apply=True)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert calls[0] == calls[1]


def test_repeated_noop_stops_before_cycle_limit(tmp_path):
    from refinery_ai.models import MigrationRun, RunStatus

    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    calls = []

    def migrate(child):
        calls.append(child)
        return MigrationRun(run_id="b" * 32, plan_id=child, status=RunStatus.COMPLETED)

    runner = ModernizationRunner(
        tmp_path,
        Settings(),
        collect=lambda: evidence(tmp_path, java="17"),
        verify_final=lambda: True,
        migrate=migrate,
    )
    result = runner.run(plan.plan_id, apply=True, max_cycles=4)
    assert "Automation stopped" in result.message
    assert len(calls) == 1


def test_resume_rejects_changed_repair_execution_settings(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    first = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path), verify_final=lambda: False
    )
    first.run(plan.plan_id, apply=True)
    changed = Settings(codex_executable="different-codex")
    second = ModernizationRunner(
        tmp_path, changed, collect=lambda: evidence(tmp_path), verify_final=lambda: True
    )
    with pytest.raises(ValueError, match="settings changed"):
        second.run(plan.plan_id, apply=True)


def test_progress_store_rejects_symlink(tmp_path):
    from refinery_ai.modernization.runner import ModernizationRunStore

    state = tmp_path / ".refinery"
    state.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (state / "modernization-runs").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match=r"symlink|escapes"):
        ModernizationRunStore(tmp_path, Settings().state_directory, "abc")


def test_final_report_includes_new_advisories(tmp_path):
    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    observed = evidence(tmp_path)
    observed.vulnerabilities = {"pkg:maven/g/a@1": [{"id": "CVE-new"}]}
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: observed, verify_final=lambda: True
    )
    result = runner.run(plan.plan_id, apply=True)
    assert any("CVE-new" in message for message in result.limitations)


@pytest.mark.parametrize("analysis_cache", [False, True])
def test_resume_after_publication_before_completion_marker(tmp_path, monkeypatch, analysis_cache):
    import subprocess

    from test_migration_runner import initialize_git_repository

    from refinery_ai.migrations.run_store import MigrationRunStore
    from refinery_ai.migrations.runner import MigrationRunner
    from refinery_ai.models import ExecutionType, VerificationResult
    from refinery_ai.modernization.evidence import collect_evidence
    from refinery_ai.modernization.policy import mode_policy
    from refinery_ai.planning_artifacts import MigrationPlanStore

    initialize_git_repository(tmp_path)
    (tmp_path / "pom.xml").write_text(
        "<project><properties><maven.compiler.release>17</maven.compiler.release></properties></project>"
    )
    subprocess.run(["git", "add", "pom.xml"], cwd=tmp_path, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-qm",
            "pom",
        ],
        cwd=tmp_path,
        check=True,
    )
    settings = Settings()

    def collect():
        return collect_evidence(tmp_path, mode_policy("minimal"), settings)

    if analysis_cache:
        (tmp_path / ".codegraph").mkdir()
        (tmp_path / ".codegraph/index.db").write_text("analysis fixture")
    initial = collect()
    plan = intent(
        tmp_path,
        mode="minimal",
        source_revision=initial.revision,
        build_fingerprint=initial.build_fingerprint,
        source_fingerprint=initial.source_fingerprint,
    )
    IntentPlanStore(tmp_path).save(plan)
    calls = []

    class Recipes:
        def run(self, snapshot, step, **kwargs):
            calls.append(step.recipe)
            path = snapshot.repository / "pom.xml"
            path.write_text(path.read_text().replace("17", "21"))
            return VerificationResult(command=["fixture"], exit_code=0, duration_seconds=0)

    child = MigrationRunner(
        MigrationPlanStore(tmp_path),
        runners={ExecutionType.OPENREWRITE: Recipes()},
        build_verifier=lambda *args, **kwargs: VerificationResult(
            command=["test"], exit_code=0, duration_seconds=0
        ),
    )
    original = MigrationRunStore.save_publication

    def crash(store, publication):
        if publication.completed:
            raise KeyboardInterrupt("publication marker")
        original(store, publication)

    monkeypatch.setattr(MigrationRunStore, "save_publication", crash)
    runner = ModernizationRunner(
        tmp_path,
        settings,
        collect=collect,
        verify_final=lambda: True,
        migrate=lambda plan_id: child.run(plan_id, apply=True, publish=True, resume_bound_run=True),
    )
    with pytest.raises(KeyboardInterrupt):
        runner.run(plan.plan_id, apply=True)
    monkeypatch.setattr(MigrationRunStore, "save_publication", original)
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert len(calls) == 1

    # Actual migration journals retain the outer invocation across interruption/recovery.
    from refinery_ai.monitor.journals import JournalCatalog

    catalog = JournalCatalog(tmp_path, settings.state_directory)
    parent = catalog.snapshot(plan.plan_id)
    children = [r for r in catalog.list_runs() if r.parent_run_id == plan.plan_id]
    assert len(children) == 1
    child_snapshot = catalog.snapshot(children[0].run_id)
    visits = {e.execution_id for e in parent.events if e.phase == "migrate"}
    assert children[0].parent_execution_id in visits
    assert child_snapshot.topology.kind == "migration"
    assert any(e.phase == "checkpoint_step" for e in child_snapshot.events)
    assert any(e.child_run_id == children[0].run_id for e in parent.events)


@pytest.mark.parametrize("remaining", [False, True])
def test_report_reconciles_original_advisories_without_editing_plan(tmp_path, remaining):
    from test_modernization_progress import advisory_case

    from refinery_ai.modernization.store import intent_digest

    plan, observed = advisory_case(tmp_path)
    observed.vulnerabilities["pkg:maven/g/a@2.0"] = [{"id": "CVE-new"}]
    if remaining:
        observed.vulnerabilities["pkg:maven/g/a@2.0"].append({"id": "CVE-original"})
    store = IntentPlanStore(tmp_path)
    store.save(plan)
    digest = intent_digest(plan)
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: observed, verify_final=lambda: True
    )
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "completed"
    assert result.objectives[-1]["status"] == ("advisory" if remaining else "satisfied")
    assert not any("pkg:maven/g/a@1.0" in item for item in result.limitations)
    assert any("CVE-new" in item for item in result.limitations)
    assert any("CVE-original" in item for item in result.limitations) == remaining
    assert "Unrelated compatibility limitation" in result.limitations
    assert intent_digest(store.load(plan.plan_id)) == digest


def test_report_retains_unverified_original_advisories_on_scan_outage(tmp_path):
    from test_modernization_progress import advisory_case

    plan, observed = advisory_case(tmp_path)
    observed.analysis[0].status = "unavailable"
    IntentPlanStore(tmp_path).save(plan)
    runner = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: observed, verify_final=lambda: True
    )
    result = runner.run(plan.plan_id, apply=True)
    assert result.objectives[-1]["status"] == "advisory"
    assert any("Unverified" in item and "CVE-original" in item for item in result.limitations)


@pytest.mark.parametrize("build_passes", [False, True])
def test_removed_dependency_finishes_without_another_batch_but_requires_final_build(
    tmp_path, monkeypatch, build_passes
):
    from test_modernization_progress import removed_dependency_case

    plan, observed, receipt = removed_dependency_case(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    # Migration linkage tests cover loading parent-bound receipts.
    monkeypatch.setattr(ModernizationRunner, "receipts", lambda self, progress: [receipt])
    runner = ModernizationRunner(
        tmp_path,
        Settings(),
        collect=lambda: observed,
        verify_final=lambda: build_passes,
        migrate=lambda _: pytest.fail("Obsolete dependency must not produce another migration"),
    )
    result = runner.run(plan.plan_id, apply=True)
    assert result.cycles == 0
    assert result.objectives[-1]["status"] == "satisfied"
    assert result.status == ("completed" if build_passes else "needs_review")


def test_failed_resumed_child_reports_advisory_scan_outage(tmp_path):
    from test_modernization_progress import advisory_case

    from refinery_ai.models import MigrationRun, RunStatus
    from refinery_ai.modernization.runner import ModernizationRunStore

    plan, observed = advisory_case(tmp_path)
    IntentPlanStore(tmp_path).save(plan)
    settings = Settings()
    runner = ModernizationRunner(
        tmp_path,
        settings,
        collect=lambda: observed,
        verify_final=lambda: False,
        migrate=lambda child: MigrationRun(
            run_id="c" * 32, plan_id=child, status=RunStatus.NEEDS_REVIEW
        ),
    )
    first = runner.run(plan.plan_id, apply=True)
    assert first.objectives[-1]["status"] == "satisfied"
    store = ModernizationRunStore(tmp_path, settings.state_directory, plan.plan_id)
    progress = store.load()
    from refinery_ai.modernization.batching import plan_batch

    batch = plan_batch(plan, progress, observed, settings)
    progress.pending_child = batch.run_id
    progress.child_ids.append(progress.pending_child)
    store.save(progress)
    observed.analysis[0].status = "unavailable"
    observed.vulnerabilities = {}
    result = runner.run(plan.plan_id, apply=True)
    assert result.status == "needs_review"
    assert result.objectives[-1]["status"] == "advisory"
    assert any("Unverified" in item and "CVE-original" in item for item in result.limitations)


def test_failed_child_reason_and_compiler_error_reach_parent_monitor(tmp_path):
    from refinery_ai.models import MigrationRun, RunStatus, StepResult, VerificationResult
    from refinery_ai.monitor.journals import JournalCatalog

    plan = intent(tmp_path)
    IntentPlanStore(tmp_path).save(plan)

    def migrate(child):
        return MigrationRun(
            run_id="c" * 32,
            plan_id=child,
            status=RunStatus.FAILED,
            steps=[
                StepResult(
                    step_id="java-framework",
                    status=RunStatus.FAILED,
                    message="Post-migration build failed",
                    verification=VerificationResult(
                        command=["mvn", "test"],
                        exit_code=1,
                        duration_seconds=1,
                        stdout="[ERROR] package javax.validation does not exist\n",
                    ),
                )
            ],
        )

    result = ModernizationRunner(
        tmp_path, Settings(), collect=lambda: evidence(tmp_path, java="17"), migrate=migrate
    ).run(plan.plan_id, apply=True)
    assert "java-framework" in result.message
    assert "Post-migration build failed" in result.message
    assert "package javax.validation does not exist" in result.message
    events = JournalCatalog(tmp_path, Settings().state_directory).snapshot(plan.plan_id).events
    assert events[-1].failure_reason == result.message
