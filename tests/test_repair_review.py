from pathlib import Path

import pytest
from test_migration_runner import initialize_git_repository
from typer.testing import CliRunner

from refinery_ai.cli import app
from refinery_ai.migrations.execution_state import MigrationPolicy
from refinery_ai.migrations.repair import MigrationRepairStage
from refinery_ai.migrations.runner import MigrationRunner
from refinery_ai.models import (
    BuildSystem,
    DiscoverySnapshot,
    ExecutionType,
    PersistedMigrationPlan,
    RecipeRecommendation,
    RunStatus,
    VerificationResult,
)
from refinery_ai.monitor.journals import JournalCatalog
from refinery_ai.planning_artifacts import MigrationPlanStore


@pytest.mark.parametrize(
    ("trigger", "deterministic", "ai", "reviewed", "response"),
    [
        ("both", False, True, True, "edited"),
        ("off", True, True, False, "findings"),
        ("ai", True, False, False, "findings"),
        ("deterministic", False, True, False, "findings"),
        ("deterministic", True, False, True, "findings"),
        ("ai", False, True, True, "findings"),
        ("both", True, True, True, "findings"),
        ("both", True, False, True, "empty"),
        ("both", False, True, True, "invalid"),
        ("both", False, False, False, "findings"),
    ],
)
def test_review_runs_once_for_matching_verified_repairs(
    tmp_path, monkeypatch, trigger, deterministic, ai, reviewed, response
):
    repository = tmp_path / "repo"
    repository.mkdir()
    initialize_git_repository(repository)
    executable = tmp_path / "review-agent"
    prompt = tmp_path / "prompt.txt"
    replies = {
        "findings": '{"findings":[{"path":"README.md","line":1,"message":"Behavior changed."}]}',
        "empty": '{"findings":[]}',
        "invalid": "invalid response",
        "edited": '{"findings":[]}',
    }
    executable.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "from pathlib import Path\n"
        'assert sys.argv[sys.argv.index("--sandbox") + 1] == "read-only"\n'
        'assert "--ignore-rules" in sys.argv and "--ignore-user-config" in sys.argv\n'
        'assert sys.argv[sys.argv.index("--model") + 1] == "configured-model"\n'
        "review_prompt = sys.stdin.read()\n"
        f"Path({str(prompt)!r}).write_text(review_prompt)\n"
        + (
            "root = next(line[14:] for line in review_prompt.splitlines() "
            'if line.startswith("Project root: "))\n'
            "assert Path(root) != Path.cwd()\n"
            'Path(root, "README.md").write_text("review changed source")\n'
            if response == "edited"
            else ""
        )
        + 'Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text('
        f"{replies[response]!r})\n"
    )
    executable.chmod(0o755)
    step = RecipeRecommendation(
        recipe="example.Upgrade",
        reason="Upgrade",
        evidence=["fixture"],
        expected_benefit="Upgrade",
        priority="high",
        confidence=1,
    )
    store = MigrationPlanStore(repository)
    store.root.mkdir(parents=True)
    (store.root / "review.json").write_text(
        PersistedMigrationPlan(
            plan_id="review",
            snapshot=DiscoverySnapshot(repository=repository, build_system=BuildSystem.MAVEN),
            steps=[step],
        ).model_dump_json()
    )
    monkeypatch.setattr(
        "refinery_ai.migrations.repair_execution.springdoc_repair_applicable",
        lambda *_: deterministic,
    )

    class Recipe:
        def run(self, snapshot, step, **kwargs):
            (snapshot.repository / "README.md").write_text("recipe version\n")
            return VerificationResult(command=["recipe"], exit_code=0, duration_seconds=0)

    class Repair:
        def __init__(self, kind: str):
            self.kind = kind

        def repair(self, repository, step, failure):
            with (repository / "README.md").open("a") as readme:
                readme.write(f"{self.kind} fix\n")
            return VerificationResult(command=["repair"], exit_code=0, duration_seconds=0)

    def verify(candidate: Path, command, **kwargs):
        text = (candidate / "README.md").read_text()
        missing = [
            kind
            for enabled, kind in [(deterministic, "deterministic"), (ai, "AI")]
            if enabled and f"{kind} fix" not in text
        ]
        if text == "fixture\n":
            missing = []
        return VerificationResult(
            command=command,
            exit_code=int(bool(missing)),
            duration_seconds=0,
            stderr="\n".join(f"cannot find symbol {kind}" for kind in missing),
        )

    result = MigrationRunner(
        store,
        runners={ExecutionType.OPENREWRITE: Recipe()},
        build_command=lambda _: ["build"],
        build_verifier=verify,
        repair_stages=(
            MigrationRepairStage("deterministic", Repair("deterministic"), 1),
            *([MigrationRepairStage("AI", Repair("AI"), 1, uses_model=True)] if ai else []),
        ),
        policy=MigrationPolicy(
            repair_backend="codex",
            review_after=trigger,
            codex_executable=str(executable),
            coding_agent_model="configured-model",
        ),
    ).run("review", apply=True)

    assert result.status is RunStatus.COMPLETED
    assert result.run_id is not None
    snapshot = JournalCatalog(repository, store.state_directory).snapshot(result.run_id)
    reviews = [event for event in snapshot.events if event.phase == "review"]
    assert len(reviews) == (2 if reviewed else 0)
    assert prompt.exists() == reviewed
    if not reviewed:
        return
    assert "review" in {node.id for node in snapshot.topology.nodes}
    report = reviews[-1].repair_review
    assert report is not None and report.agent == "codex"
    assert report.repairs == [
        kind for enabled, kind in [(deterministic, "deterministic"), (ai, "ai")] if enabled
    ]
    assert "-fixture" not in prompt.read_text()
    if deterministic:
        assert "+deterministic fix" in prompt.read_text()
    if ai:
        assert "+AI fix" in prompt.read_text()
    assert reviews[-1].sequence < next(
        event.sequence for event in snapshot.events if event.phase == "checkpoint_step"
    )
    if response == "findings":
        assert report.findings[0].message == "Behavior changed."
    elif response == "empty":
        assert not report.findings and report.unavailable_reason is None
    else:
        assert report.unavailable_reason and not report.findings
    assert (repository / "README.md").read_text().startswith("recipe version\n")
    assert "review changed source" not in (repository / "README.md").read_text()


def test_internal_review_requires_enabled_internal_mode_before_starting(tmp_path, monkeypatch):
    monkeypatch.delenv("REFINERY_REVIEW_AGENT", raising=False)
    result = CliRunner().invoke(
        app, ["migrate", str(tmp_path), "--apply", "--review-after", "both"]
    )
    assert result.exit_code == 2
    assert "Internal review requires" in result.output


@pytest.mark.parametrize(
    ("budget", "second", "final_outcome", "keeps_followup"),
    [
        (0, "clean", "findings_reported", False),
        (2, "clean", "no_findings", True),
        (2, "internal", "no_findings", True),
        (2, "repeat", "review_findings_repeated", True),
        (1, "new", "review_attempt_limit_reached", True),
        (2, "broken", "review_repair_rolled_back", False),
        (2, "second_broken", "review_repair_rolled_back", True),
        (2, "verify_changes_test", "review_repair_rolled_back", False),
        (2, "noop", "review_repair_rejected", False),
        (1, "two_steps", "review_attempt_limit_reached", False),
        (1, "interrupted", "review_attempt_limit_reached", False),
        (1, "lost_journal", "review_attempt_limit_reached", False),
    ],
)
def test_opt_in_review_repair_loop(
    tmp_path, monkeypatch, budget, second, final_outcome, keeps_followup
):
    from refinery_ai.repair_review import ReviewFinding, ReviewFindings

    repository = tmp_path / "repo"
    repository.mkdir()
    initialize_git_repository(repository)
    store = MigrationPlanStore(repository)
    store.root.mkdir(parents=True)
    step = RecipeRecommendation(
        recipe="example.Upgrade",
        reason="Upgrade",
        evidence=["fixture"],
        expected_benefit="Upgrade",
        priority="high",
        confidence=1,
    )
    (store.root / "loop.json").write_text(
        PersistedMigrationPlan(
            plan_id="loop",
            snapshot=DiscoverySnapshot(repository=repository, build_system=BuildSystem.MAVEN),
            steps=(
                [step, step.model_copy(update={"recipe": "example.Second"})]
                if second == "two_steps"
                else [step]
            ),
        ).model_dump_json()
    )

    executable = tmp_path / "patch-agent"
    prompt = tmp_path / "prompt"
    executable.write_text(
        "#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\n"
        'assert "--sandbox" in sys.argv and "workspace-write" in sys.argv\n'
        f"with Path({str(prompt)!r}).open('a') as log: log.write(sys.stdin.read())\n"
        + (
            'with Path("README.md").open("a") as handle: handle.write("followup\\n")\n'
            if second != "noop"
            else ""
        )
    )
    executable.chmod(0o755)
    reviews = []
    monkeypatch.setattr(
        "refinery_ai.migrations.repair_execution.springdoc_repair_applicable",
        lambda *_: True,
    )

    def review(repository, step, verification, diff, executable, timeout, **kwargs):
        reviews.append(diff)
        assert verification.green
        assert "+initial repair" in diff
        if "+followup" in diff:
            assert second != "verify_changes_test", "Re-reviewed a candidate that changed tests"
            assert kwargs["previous_findings"][0].message == "Incorrect behavior."
            if second in ("clean", "two_steps", "internal"):
                return ReviewFindings(findings=[])
            message = "  incorrect   behavior! " if second == "repeat" else "Another issue"
            return ReviewFindings(
                findings=[ReviewFinding(path="./README.md", line=10, message=message)]
            )
        return ReviewFindings(
            findings=[ReviewFinding(path="README.md", line=2, message="Incorrect behavior.")]
        )

    monkeypatch.setattr("refinery_ai.migrations.review_execution.review_with_codex", review)

    test_file = Path("src/test/java/ExistingTest.java")
    original_test = "class ExistingTest { boolean result = false; }"

    class Recipe:
        def run(self, snapshot, step, **kwargs):
            (snapshot.repository / "README.md").write_text("recipe version\n")
            if second == "verify_changes_test":
                test = snapshot.repository / test_file
                test.parent.mkdir(parents=True, exist_ok=True)
                test.write_text(original_test)
            return VerificationResult(command=["recipe"], exit_code=0, duration_seconds=0)

    class Repair:
        def repair(self, repository, step, failure):
            with (repository / "README.md").open("a") as readme:
                readme.write("initial repair\n")
            return VerificationResult(command=["repair"], exit_code=0, duration_seconds=0)

    def verify(candidate, command, **kwargs):
        text = (candidate / "README.md").read_text()
        if second == "verify_changes_test" and "followup" in text:
            (candidate / test_file).write_text("class ExistingTest { boolean result = true; }")
        green = (
            text != "recipe version\n"
            and not (second == "broken" and "followup" in text)
            and not (second == "second_broken" and text.count("followup") == 2)
        )
        return VerificationResult(command=command, exit_code=int(not green), duration_seconds=0)

    stages = (MigrationRepairStage("deterministic", Repair(), 1),)
    model_options = []
    if second == "internal":
        from refinery_ai.agents.ai_repair import AiRepairAgent
        from refinery_ai.config import Settings

        class InternalModel:
            async def ainvoke(self, messages, **kwargs):
                return self.invoke(messages, **kwargs)

            def invoke(self, messages, **kwargs):
                content = messages["messages"][0]["content"]
                if "Review the verified repair diff" in content:
                    reviews.append(content)
                    assert "+initial repair" in content
                    if "+followup" in content:
                        assert "Previously reported findings" in content
                        return {"structured_response": {"findings": []}}
                    return {
                        "structured_response": {
                            "findings": [
                                {"path": "README.md", "line": 2, "message": "Incorrect behavior."},
                            ]
                        }
                    }
                prompt.write_text(content)
                return {
                    "structured_response": {
                        "diagnosis": "Incorrect behavior",
                        "summary": "Corrected behavior",
                        "files": [
                            {
                                "path": "README.md",
                                "content": "recipe version\ninitial repair\nfollowup\n",
                            }
                        ],
                    }
                }

        def repair_model(*args, **options):
            model_options.append(options)
            return InternalModel()

        monkeypatch.setattr("refinery_ai.agents.ai_repair._repair_model", repair_model)
        monkeypatch.setattr("refinery_ai.agents.ai_repair.create_agent", lambda model, **__: model)
        settings = Settings(
            _env_file=None,
            repair_mode="local",
            repair_model="ollama:fixture",
            ollama_base_url="http://127.0.0.1:11434",
        )
        stages += (MigrationRepairStage("AI", AiRepairAgent(settings), 1, uses_model=True),)
        executable.unlink()

    runner = MigrationRunner(
        store,
        runners={ExecutionType.OPENREWRITE: Recipe()},
        build_command=lambda _: ["build"],
        build_verifier=verify,
        repair_stages=stages,
        policy=MigrationPolicy(
            review_after="both",
            review_agent="codex",
            codex_executable=str(executable),
            coding_agent_permissions="managed",
            repair_backend="internal" if second == "internal" else "codex",
            repair_mode="local" if second == "internal" else "disabled",
            repair_model="ollama:fixture" if second == "internal" else None,
            review_repair_attempts=budget,
        ),
    )
    if second in ("interrupted", "lost_journal"):
        run_ids = []

        def interrupt(event):
            if event.phase == "repair_review_findings" and event.lifecycle == "started":
                run_ids.append(event.run_id)
                raise KeyboardInterrupt

        runner.event_observer = interrupt
        with pytest.raises(KeyboardInterrupt):
            runner.run("loop", apply=True)
        runner.event_observer = None
        if second == "lost_journal":
            (
                repository / store.state_directory / "migration-events" / f"{run_ids[0]}.jsonl"
            ).unlink()
        result = runner.run("loop", apply=True, resume_run_id=run_ids[0])
    else:
        result = runner.run("loop", apply=True)
    assert result.status is RunStatus.COMPLETED
    snapshot = JournalCatalog(repository, store.state_directory).snapshot(result.run_id)
    events = [event for event in snapshot.events if event.lifecycle == "completed"]
    assert all(
        e.repair_review.agent == ("internal" if second == "internal" else "codex")
        for e in events
        if e.repair_review is not None
    )
    assert len(reviews) == (
        3
        if second == "two_steps"
        else 2
        if keeps_followup or second in ("interrupted", "lost_journal")
        else 1
    )
    attempts = [e for e in events if e.phase == "repair_review_findings"]
    assert len(attempts) == (
        2
        if second == "second_broken"
        else int(bool(budget) and second not in ("interrupted", "lost_journal"))
    )
    assert all(
        event.repair_stage == ("internal" if second == "internal" else "codex")
        for event in attempts
    )
    if second == "interrupted":
        interrupted = next(
            e
            for e in snapshot.events
            if e.phase == "repair_review_findings" and e.lifecycle == "interrupted"
        )
        assert interrupted.repair_attempt == 1
        assert interrupted.repair_stage == "codex"
    assert final_outcome in [e.outcome for e in events]
    if budget and second not in ("interrupted", "lost_journal"):
        assert "Incorrect behavior." in prompt.read_text()
    else:
        assert not prompt.exists()
    text = (repository / "README.md").read_text()
    if second == "internal":
        assert len(model_options) == 3
        assert all(
            options["timeout"] == 120 and options["max_retries"] == 0
            for options in model_options[1:]
        )
    assert "initial repair" in text
    assert text.count("followup") == int(keeps_followup)
    if second == "verify_changes_test":
        assert (repository / test_file).read_text() == original_test


def test_automatic_review_repairs_require_review(tmp_path, monkeypatch):
    monkeypatch.delenv("REFINERY_REVIEW_AGENT", raising=False)
    result = CliRunner().invoke(
        app,
        [
            "migrate",
            str(tmp_path),
            "--apply",
            "--review-after",
            "off",
            "--review-repair-attempts",
            "2",
        ],
    )
    assert result.exit_code == 2
    assert "Review repair attempts require --review-after" in result.output


def test_automatic_review_repairs_require_permission_for_external_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("REFINERY_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    result = CliRunner().invoke(
        app,
        [
            "migrate",
            str(tmp_path),
            "--apply",
            "--repair-backend",
            "codex",
            "--repair-mode",
            "local",
            "--review-after",
            "both",
            "--review-agent",
            "codex",
            "--review-repair-attempts",
            "1",
        ],
    )
    assert result.exit_code == 2
    assert "External review repairs" in result.output


def test_internal_review_repairs_require_enabled_internal_mode(tmp_path):
    result = CliRunner().invoke(
        app,
        [
            "migrate",
            str(tmp_path),
            "--apply",
            "--repair-backend",
            "internal",
            "--repair-mode",
            "disabled",
            "--review-after",
            "both",
            "--review-agent",
            "codex",
            "--review-repair-attempts",
            "1",
        ],
    )
    assert result.exit_code == 2
    assert "Internal review requires" in result.output


@pytest.mark.parametrize(
    ("backend", "required_flag"),
    [("pi", "--no-tools"), ("claude", "--restricted"), ("opencode", "--pure")],
)
def test_configured_cli_review_runs_without_editing_tools(tmp_path, backend, required_flag):
    from refinery_ai.agents.cli_review import review_with_cli
    from refinery_ai.agents.repair_backend import build_coding_agent
    from refinery_ai.models import RepairBackend

    executable = tmp_path / backend
    executable.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"assert {required_flag!r} in sys.argv\n"
        'assert "--model" in sys.argv and "configured-review-model" in sys.argv\n'
        f"if {backend!r} == 'opencode':\n"
        '    assert json.loads(os.environ["OPENCODE_PERMISSION"]) == {"*": "deny"}\n'
        'assert "verified diff" in sys.stdin.read()\n'
        "print(json.dumps({'findings': []}))\n"
    )
    executable.chmod(0o755)
    policy = MigrationPolicy(
        repair_backend=backend,
        coding_agent_model="configured-review-model",
        **{backend + "_executable": str(executable)},
    )
    agent = build_coding_agent(policy, read_only=True)
    report = review_with_cli(RepairBackend(backend), agent, "verified diff", 10)
    assert report.findings == []


def test_advisory_review_validates_selected_coding_agent_before_starting(tmp_path):
    result = CliRunner().invoke(
        app,
        [
            "migrate",
            str(tmp_path),
            "--apply",
            "--repair-mode",
            "disabled",
            "--repair-backend",
            "codex",
            "--review-after",
            "both",
            "--coding-agent-provider",
            "mistaken-override",
        ],
    )
    assert result.exit_code == 2
    assert "Configure the provider" in result.output
