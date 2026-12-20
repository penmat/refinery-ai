import pytest
from typer.testing import CliRunner

import refinery_ai.cli as cli


def test_mode_requires_target():
    result = CliRunner().invoke(cli.app, ["plan", "--mode", "full"])
    assert result.exit_code == 2
    assert "target" in result.output.lower()


def test_mode_profile_conflict():
    result = CliRunner().invoke(
        cli.app, ["plan", "--target-java", "21", "--mode", "minimal", "--profile", "anything"]
    )
    assert result.exit_code == 2
    assert "profile" in result.output.lower()


def test_target_only_defaults_recommended(tmp_path, monkeypatch):
    from test_modernization_models import intent

    calls = []

    def resolve(repository, target_java, mode, settings, **kwargs):
        calls.append((target_java, mode))
        return intent(tmp_path)

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    result = CliRunner().invoke(
        cli.app, ["plan", "--repository", str(tmp_path), "--target-java", "21"]
    )
    assert result.exit_code == 0, result.output
    assert calls == [(21, "recommended")]


def test_run_requires_apply():
    result = CliRunner().invoke(cli.app, ["run", "--target-java", "21"])
    assert result.exit_code == 2
    assert "apply" in result.output


def test_mode_plan_preserves_catalog_flags_and_goal(tmp_path, monkeypatch):
    from test_modernization_models import intent

    def resolve(repository, target_java, mode, settings, **kwargs):
        assert not settings.recipe_catalog_verify_ssl
        assert kwargs["refresh_recipe_catalog"] is True
        assert kwargs["goal"] == "Keep APIs stable"
        return intent(tmp_path)

    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    result = CliRunner().invoke(
        cli.app,
        [
            "plan",
            str(tmp_path),
            "--target-java",
            "21",
            "--no-catalog-verify-ssl",
            "--refresh-recipe-catalog",
            "--goal",
            "Keep APIs stable",
        ],
    )
    assert result.exit_code == 0, str(result.exception)


def test_run_starts_monitored_request_and_forwards_options(tmp_path, monkeypatch):
    from refinery_ai.modernization.runner import ModernizationRunResult

    calls = []

    def start(self, **kwargs):
        calls.append(kwargs)
        return ModernizationRunResult(
            plan_id="a" * 32, status="completed", cycles=0, message="done"
        )

    def unmonitored(*args, **kwargs):
        raise AssertionError("CLI must not resolve before the graph starts")

    monkeypatch.setattr("refinery_ai.modernization.runner.ModernizationRunner.run_new", start)
    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", unmonitored)
    result = CliRunner().invoke(
        cli.app,
        [
            "run",
            "--repository",
            str(tmp_path),
            "--target-java",
            "21",
            "--mode",
            "full",
            "--apply",
            "--refresh-recipe-catalog",
            "Keep APIs stable",
            "--max-cycles",
            "3",
        ],
    )
    assert result.exit_code == 0, result.output
    assert calls == [
        dict(
            target_java=21,
            mode="full",
            apply=True,
            max_cycles=3,
            refresh_recipe_catalog=True,
            goal="Keep APIs stable",
        )
    ]


def test_cli_analysis_progress_is_visible_before_initial_planning(tmp_path, monkeypatch):
    from test_modernization_models import intent
    from test_modernization_progress import evidence

    from refinery_ai.config import Settings
    from refinery_ai.modernization.store import IntentPlanStore
    from refinery_ai.monitor.journals import JournalCatalog
    from refinery_ai.progress import report_progress

    catalog = JournalCatalog(tmp_path, Settings().state_directory)

    def collect(repository, policy, settings, *, summary_run_id):
        assert policy.sonarqube
        report_progress("Starting SonarQube")
        runs = catalog.list_runs()
        assert len(runs) == 1
        assert summary_run_id == runs[0].run_id
        event = catalog.snapshot(runs[0].run_id).events[-1]
        assert (event.phase, event.lifecycle, event.progress_message) == (
            "analyze",
            "progress",
            "Starting SonarQube",
        )
        return evidence(tmp_path)

    def resolve(repository, target_java, mode, settings, **kwargs):
        plan = intent(tmp_path, plan_id=kwargs["plan_id"], blocked_reasons=["unsupported"])
        IntentPlanStore(tmp_path).save(plan)
        return plan

    monkeypatch.setattr("refinery_ai.modernization.runner.collect_evidence", collect)
    monkeypatch.setattr("refinery_ai.modernization.resolver.resolve_intent", resolve)
    result = CliRunner().invoke(
        cli.app,
        ["run", "--repository", str(tmp_path), "--target-java", "21", "--mode", "full", "--apply"],
    )
    assert result.exit_code == 1, result.output
    assert "Destination blocked: unsupported" in result.output
    run = catalog.list_runs()[0]
    assert run.status == "needs_review"
    assert any(
        e.phase == "plan" and e.lifecycle == "completed"
        for e in catalog.snapshot(run.run_id).events
    )


@pytest.mark.parametrize(("status", "exit_code"), [("completed", 0), ("needs_review", 1)])
def test_run_writes_dedicated_result_artifact(tmp_path, monkeypatch, status, exit_code):
    from refinery_ai.modernization.runner import ModernizationRunResult

    outcome = ModernizationRunResult(
        plan_id="a" * 32,
        status=status,
        cycles=2,
        message="Review remaining obligations",
        limitations=["Sonar unavailable"],
        objectives=[{"id": "security", "status": "pending"}],
        findings=[{"status": "needs_review", "reason": "Review finding"}],
        followup_plans=["b" * 32],
    )
    monkeypatch.setattr(
        "refinery_ai.modernization.runner.ModernizationRunner.run_new",
        lambda self, **kwargs: outcome,
    )
    result_file = tmp_path / "artifacts" / "result.json"
    result = CliRunner().invoke(
        cli.app,
        [
            "run",
            "--repository",
            str(tmp_path),
            "--target-java",
            "21",
            "--apply",
            "--result-json",
            str(result_file),
        ],
    )
    assert result.exit_code == exit_code, result.output
    assert ModernizationRunResult.model_validate_json(result_file.read_text()) == outcome


@pytest.mark.parametrize("with_manifest", [False, True])
def test_run_passes_explicit_verification_manifest_to_planning(
    tmp_path, monkeypatch, with_manifest
):
    from refinery_ai.modernization.runner import ModernizationRunResult

    manifest = tmp_path / "checks.yaml"
    manifest.write_text("schema_version: 1\nchecks: []\n")
    observed = []

    def start(self, **kwargs):
        observed.append(self.settings.migration_verification_manifest)
        return ModernizationRunResult(
            plan_id="a" * 32, status="completed", cycles=0, message="done"
        )

    monkeypatch.setattr("refinery_ai.modernization.runner.ModernizationRunner.run_new", start)
    arguments = ["run", "--target-java", "21", "--apply", "--repository", str(tmp_path)]
    if with_manifest:
        arguments.extend(["--verification-manifest", str(manifest)])
    result = CliRunner().invoke(cli.app, arguments)
    assert result.exit_code == 0, str(result.exception)
    assert observed == [manifest if with_manifest else None]


def test_profile_run_rejects_verification_manifest(tmp_path):
    manifest = tmp_path / "checks.yaml"
    manifest.write_text("schema_version: 1\nchecks: []\n")
    result = CliRunner().invoke(
        cli.app,
        [
            "run",
            "--profile",
            "anything",
            "--verification-manifest",
            str(manifest),
            "--apply",
        ],
    )
    assert result.exit_code == 2
    assert "requires a modernization" in result.output


@pytest.mark.parametrize("source", ["flag", "environment"])
def test_saved_plan_rejects_new_manifest_configuration(tmp_path, monkeypatch, source):
    manifest = tmp_path / "checks.yaml"
    manifest.write_text("schema_version: 1\nchecks: []\n")
    arguments = ["run", "--modernization-plan", "a" * 32, "--apply"]
    if source == "flag":
        arguments.extend(["--verification-manifest", str(manifest)])
    else:
        monkeypatch.setenv("REFINERY_MIGRATION_VERIFICATION_MANIFEST", str(manifest))
    result = CliRunner().invoke(cli.app, arguments)
    assert result.exit_code == 2
    assert "frozen" in result.output
    assert "new plan" in result.output
