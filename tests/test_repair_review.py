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
            review_after=trigger, review_agent="codex", codex_executable=str(executable)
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


def test_review_requires_an_explicit_agent_before_starting(tmp_path, monkeypatch):
    monkeypatch.delenv("REFINERY_REVIEW_AGENT", raising=False)
    result = CliRunner().invoke(
        app, ["migrate", str(tmp_path), "--apply", "--review-after", "both"]
    )
    assert result.exit_code == 2
    assert "requires --review-agent" in result.output
