import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from refinery_ai.cli import app
from refinery_ai.corpus_run import (
    CorpusProjectResult,
    CorpusRunner,
    load_attempted_project_ids,
    load_corpus,
    load_failed_project_ids,
)


def _corpus(path: Path) -> Path:
    path.write_text(
        """\
schema_version: 1
corpus:
  id: sample
projects:
  - id: first
    name: First
    repo_url: https://example.com/first.git
    tier: easy
    ref: v2.6.2
    test_configuration_needed: true
    baseline_test: true
    baseline_migrations:
      - org.example.UpgradeOne
      - org.example.UpgradeTwo
  - id: second
    name: Second
    repo_url: https://example.com/second.git
    tier: normal
"""
    )
    return path


def test_corpus_runner_uses_ai_repair_by_default(tmp_path: Path, monkeypatch: Any) -> None:
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    commands: list[list[str]] = []

    def execute(command: list[str], log: Any, *, timeout: int) -> tuple[int, None]:
        commands.append(command)
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: "abc123"))
    monkeypatch.setattr(
        CorpusRunner, "_profile_state", lambda self, repository, profile=None: (2, True)
    )
    result = CorpusRunner(corpus, tmp_path / "run", profile="profile").run([corpus.projects[0]])

    assert result.projects[0].status == "completed"
    assert result.projects[0].source_revision == "abc123"
    assert result.projects[0].requested_ref == "v2.6.2"
    assert result.projects[0].profile_cycles == 2
    assert result.profiles == ["profile"]
    assert [stage.profile for stage in result.projects[0].profile_stages] == ["profile"]
    assert result.projects[0].tier == "easy"
    assert result.projects[0].baseline_test is True
    assert corpus.projects[0].baseline_migrations == [
        "org.example.UpgradeOne",
        "org.example.UpgradeTwo",
    ]
    assert corpus.projects[1].baseline_test is False
    assert commands[0][:3] == ["git", "clone", "--quiet"]
    assert commands[1][-2:] == ["--quiet", "v2.6.2"]
    assert "--repair-mode" in commands[2]
    assert commands[2][commands[2].index("--repair-mode") + 1] == "configured-provider"
    assert (tmp_path / "run" / "summary.json").is_file()


def test_corpus_runner_applies_profiles_in_order_to_the_same_checkout(
    tmp_path: Path, monkeypatch: Any
) -> None:
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    commands: list[list[str]] = []
    revisions = iter(["source", "source", "java17", "java17", "java21"])

    def execute(command: list[str], log: Any, *, timeout: int) -> tuple[int, None]:
        commands.append(command)
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: next(revisions)))
    monkeypatch.setattr(
        CorpusRunner, "_profile_state", lambda self, repository, profile=None: (1, True)
    )

    result = CorpusRunner(
        corpus,
        tmp_path / "run",
        profiles=["java17", "java21"],
    ).run([corpus.projects[1]])

    run_commands = commands[1:]
    assert [command[command.index("--profile") + 1] for command in run_commands] == [
        "java17",
        "java21",
    ]
    project = result.projects[0]
    assert project.status == "completed"
    assert project.result_revision == "java21"
    assert [stage.source_revision for stage in project.profile_stages] == ["source", "java17"]
    assert [stage.result_revision for stage in project.profile_stages] == ["java17", "java21"]


def test_corpus_runner_stops_profile_pipeline_after_failure(
    tmp_path: Path, monkeypatch: Any
) -> None:
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    commands: list[list[str]] = []
    exit_codes = iter([(0, None), (1, "java17 failed")])

    def execute(command: list[str], log: Any, *, timeout: int) -> tuple[int, str | None]:
        commands.append(command)
        return next(exit_codes)

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: "revision"))

    result = CorpusRunner(
        corpus,
        tmp_path / "run",
        profiles=["java17", "java21"],
    ).run([corpus.projects[1]])

    assert len(commands) == 2
    assert result.projects[0].status == "failed"
    assert [stage.profile for stage in result.projects[0].profile_stages] == ["java17"]
    assert result.projects[0].profile_stages[0].error == "java17 failed"


def test_corpus_runner_runs_projects_concurrently_and_preserves_order(
    tmp_path: Path, monkeypatch: Any
) -> None:
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    active = 0
    maximum_active = 0
    lock = threading.Lock()

    def run_project(self: CorpusRunner, project: Any) -> CorpusProjectResult:
        nonlocal active, maximum_active
        with lock:
            active += 1
            maximum_active = max(maximum_active, active)
        time.sleep(0.04 if project.id == "first" else 0.01)
        with lock:
            active -= 1
        now = datetime.now(UTC)
        return CorpusProjectResult(
            id=project.id,
            name=project.name,
            repo_url=str(project.repo_url),
            status="completed",
            ai_patching=self.ai_patching,
            elapsed_seconds=0.01,
            started_at=now,
            finished_at=now,
            repository=str(tmp_path / project.id),
            log=str(tmp_path / f"{project.id}.log"),
        )

    monkeypatch.setattr(CorpusRunner, "_run_project", run_project)
    result = CorpusRunner(corpus, tmp_path / "parallel-run", profile="profile", jobs=2).run(
        corpus.projects
    )

    assert maximum_active == 2
    assert [project.id for project in result.projects] == ["first", "second"]
    assert result.jobs == 2


def test_run_corpus_can_disable_ai_and_select_projects(tmp_path: Path, monkeypatch: Any) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    calls: list[tuple[list[str], bool]] = []

    class FakeRunner:
        def __init__(self, corpus: Any, output: Path, **kwargs: Any) -> None:
            self.ai_patching = kwargs["ai_patching"]

        def run(self, projects: Any) -> Any:
            calls.append(([project.id for project in projects], self.ai_patching))
            return type("Result", (), {"projects": []})()

    monkeypatch.setattr("refinery_ai.cli.CorpusRunner", FakeRunner)
    result = CliRunner().invoke(
        app,
        [
            "run-corpus",
            str(corpus_path),
            "--project",
            "second",
            "--no-ai-patching",
            "--output-directory",
            str(tmp_path / "output"),
        ],
    )

    assert result.exit_code == 0
    assert calls == [(["second"], False)]


def test_run_corpus_accepts_an_ordered_profile_pipeline(tmp_path: Path, monkeypatch: Any) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    calls: list[list[str]] = []

    class FakeRunner:
        def __init__(self, corpus: Any, output: Path, **kwargs: Any) -> None:
            calls.append(kwargs["profiles"])

        def run(self, projects: Any) -> Any:
            return type("Result", (), {"projects": []})()

    monkeypatch.setattr("refinery_ai.cli.CorpusRunner", FakeRunner)
    result = CliRunner().invoke(
        app,
        [
            "run-corpus",
            str(corpus_path),
            "--profile",
            "spring-boot-3.2-java-17",
            "--profile",
            "spring-boot-3.5-java-21",
        ],
    )

    assert result.exit_code == 0
    assert calls == [["spring-boot-3.2-java-17", "spring-boot-3.5-java-21"]]
    assert "spring-boot-3.2-java-17 -> spring-boot-3.5-java-21" in result.output


def test_run_corpus_skips_projects_needing_test_configuration_by_default(
    tmp_path: Path, monkeypatch: Any
) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    calls: list[list[str]] = []

    class FakeRunner:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def run(self, projects: Any) -> Any:
            calls.append([project.id for project in projects])
            return type("Result", (), {"projects": []})()

    monkeypatch.setattr("refinery_ai.cli.CorpusRunner", FakeRunner)
    result = CliRunner().invoke(app, ["run-corpus", str(corpus_path)])

    assert result.exit_code == 0
    assert calls == [["second"]]
    assert "Skipping 1 project(s)" in result.output


def test_run_corpus_can_include_projects_needing_test_configuration(
    tmp_path: Path, monkeypatch: Any
) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    calls: list[list[str]] = []

    class FakeRunner:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def run(self, projects: Any) -> Any:
            calls.append([project.id for project in projects])
            return type("Result", (), {"projects": []})()

    monkeypatch.setattr("refinery_ai.cli.CorpusRunner", FakeRunner)
    result = CliRunner().invoke(
        app,
        ["run-corpus", str(corpus_path), "--include-test-configuration-needed"],
    )

    assert result.exit_code == 0
    assert calls == [["first", "second"]]


def test_run_corpus_can_select_only_baseline_tests(tmp_path: Path, monkeypatch: Any) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    calls: list[list[str]] = []

    class FakeRunner:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def run(self, projects: Any) -> Any:
            calls.append([project.id for project in projects])
            return type("Result", (), {"projects": []})()

    monkeypatch.setattr("refinery_ai.cli.CorpusRunner", FakeRunner)
    result = CliRunner().invoke(
        app,
        [
            "run-corpus",
            str(corpus_path),
            "--baseline-tests-only",
            "--include-test-configuration-needed",
        ],
    )

    assert result.exit_code == 0
    assert calls == [["first"]]
    assert "Selected 1 baseline test project(s)." in result.output


def test_run_corpus_reports_when_no_baseline_tests_match(tmp_path: Path) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")

    result = CliRunner().invoke(
        app,
        ["run-corpus", str(corpus_path), "--baseline-tests-only", "--tier", "normal"],
    )

    assert result.exit_code == 2
    assert "No corpus projects matched the selection." in result.output


def test_load_failed_project_ids_accepts_run_directory(tmp_path: Path) -> None:
    run = tmp_path / "prior-run"
    run.mkdir()
    (run / "summary.json").write_text(
        '{"projects": ['
        '{"id": "first", "status": "failed"},'
        '{"id": "second", "status": "completed"},'
        '{"id": "third", "status": "timed-out"}'
        "]}\n"
    )

    assert load_failed_project_ids(run) == {"first", "third"}


def test_load_attempted_project_ids_combines_run_history(tmp_path: Path) -> None:
    history = tmp_path / "corpus-runs"
    for name, project_ids in (("run-1", ("first",)), ("run-2", ("second", "third"))):
        run = history / name
        run.mkdir(parents=True)
        projects = ",".join(
            f'{{"id": "{project_id}", "status": "failed"}}' for project_id in project_ids
        )
        (run / "summary.json").write_text(f'{{"projects": [{projects}]}}\n')

    assert load_attempted_project_ids(history) == {"first", "second", "third"}


def test_run_corpus_can_select_only_new_projects(tmp_path: Path, monkeypatch: Any) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    history = tmp_path / "history"
    prior = history / "prior"
    prior.mkdir(parents=True)
    (prior / "summary.json").write_text('{"projects": [{"id": "first", "status": "failed"}]}\n')
    calls: list[list[str]] = []

    class FakeRunner:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def run(self, projects: Any) -> Any:
            calls.append([project.id for project in projects])
            return type("Result", (), {"projects": []})()

    monkeypatch.setattr("refinery_ai.cli.CorpusRunner", FakeRunner)
    result = CliRunner().invoke(
        app,
        ["run-corpus", str(corpus_path), "--only-new", "--run-history", str(history)],
    )

    assert result.exit_code == 0
    assert calls == [["second"]]
    assert "Selected 1 new project(s)" in result.output


def test_run_corpus_rejects_only_new_with_rerun_failed(tmp_path: Path) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    prior = tmp_path / "summary.json"
    prior.write_text('{"projects": []}\n')

    result = CliRunner().invoke(
        app,
        [
            "run-corpus",
            str(corpus_path),
            "--only-new",
            "--rerun-failed-from",
            str(prior),
        ],
    )

    assert result.exit_code == 2
    assert "cannot be combined" in result.output


def test_run_corpus_reruns_failures_but_still_skips_test_configuration(
    tmp_path: Path, monkeypatch: Any
) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    prior_summary = tmp_path / "prior-summary.json"
    prior_summary.write_text(
        '{"projects": [{"id": "first", "status": "failed"},{"id": "second", "status": "failed"}]}\n'
    )
    calls: list[list[str]] = []

    class FakeRunner:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def run(self, projects: Any) -> Any:
            calls.append([project.id for project in projects])
            return type("Result", (), {"projects": []})()

    monkeypatch.setattr("refinery_ai.cli.CorpusRunner", FakeRunner)
    result = CliRunner().invoke(
        app,
        ["run-corpus", str(corpus_path), "--rerun-failed-from", str(prior_summary)],
    )

    assert result.exit_code == 0
    assert calls == [["second"]]
    assert "Selected 2 unsuccessful project(s)" in result.output
    assert "Skipping 1 project(s)" in result.output


def test_run_corpus_rejects_unknown_project(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app,
        ["run-corpus", str(_corpus(tmp_path / "corpus.yaml")), "--project", "missing"],
    )

    assert result.exit_code == 2
    assert "Unknown project ID(s): missing" in result.output


def test_corpus_runner_distinguishes_checkout_failure(tmp_path: Path, monkeypatch: Any) -> None:
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    exit_codes = iter([(0, None), (1, "unknown ref")])
    monkeypatch.setattr(CorpusRunner, "_execute", lambda *args, **kwargs: next(exit_codes))

    result = CorpusRunner(corpus, tmp_path / "run", profile="profile").run([corpus.projects[0]])

    assert result.projects[0].status == "checkout-failed"
    assert result.projects[0].error == "unknown ref"


def test_corpus_forwards_explicit_agent_configuration_to_child(
    tmp_path: Path, monkeypatch: Any
) -> None:
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    commands = []
    monkeypatch.setattr(
        CorpusRunner,
        "_execute",
        staticmethod(lambda command, log, **kwargs: (commands.append(command) or 0, None)),
    )
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: "abc"))
    monkeypatch.setattr(CorpusRunner, "_profile_state", lambda *args: (1, True))
    CorpusRunner(
        corpus,
        tmp_path / "out",
        profile="test",
        repair_backend="pi",
        review_after="both",
        review_agent="codex",
        review_repair_attempts=2,
        coding_agent_model="local/model",
        coding_agent_provider="custom",
        pi_executable="/custom/pi",
        opencode_executable="/custom/opencode",
        codex_executable="/custom/codex",
        claude_executable="/custom/claude",
        coding_agent_permissions="inherit",
        ai_patching=False,
    ).run([corpus.projects[1]])
    command = commands[-1]
    for flag, value in [
        ("--repair-backend", "pi"),
        ("--review-after", "both"),
        ("--review-agent", "codex"),
        ("--review-repair-attempts", "2"),
        ("--opencode-executable", "/custom/opencode"),
        ("--codex-executable", "/custom/codex"),
        ("--claude-executable", "/custom/claude"),
        ("--coding-agent-permissions", "inherit"),
        ("--coding-agent-model", "local/model"),
        ("--coding-agent-provider", "custom"),
        ("--repair-mode", "disabled"),
    ]:
        assert command[command.index(flag) + 1] == value


def test_corpus_omitted_permissions_do_not_become_explicit_in_child(tmp_path, monkeypatch):
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    commands = []
    monkeypatch.setattr(
        CorpusRunner,
        "_execute",
        staticmethod(lambda command, log, **kwargs: (commands.append(command) or 0, None)),
    )
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: "abc"))
    monkeypatch.setattr(CorpusRunner, "_profile_state", lambda *args: (1, True))
    CorpusRunner(corpus, tmp_path / "out", profile="test").run([corpus.projects[1]])
    assert "--coding-agent-permissions" not in commands[-1]
    assert commands[-1][commands[-1].index("--review-after") + 1] == "off"


@pytest.mark.parametrize("mode", ["full", "minimal", "recommended", None])
def test_run_corpus_dispatches_modernization_and_records_target(
    tmp_path: Path, monkeypatch: Any, mode: str | None
) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    output = tmp_path / "output"
    commands: list[list[str]] = []

    def execute(command: list[str], log: Any, *, timeout: int) -> tuple[int, None]:
        commands.append(command)
        if "run" in command:
            assert timeout == 300
            Path(command[command.index("--result-json") + 1]).write_text(
                json.dumps(_modernization_result("completed"))
            )
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: "abc123"))
    arguments = [
        "run-corpus",
        str(corpus_path),
        "--target-java",
        "21",
        "--project",
        "first",
        "--include-test-configuration-needed",
        "--output-directory",
        str(output),
        "--max-cycles",
        "7",
        "--project-timeout",
        "300",
        "--jobs",
        "2",
        "--repair-backend",
        "codex",
        "--coding-agent-model",
        "test-model",
        "--coding-agent-permissions",
        "inherit",
        "--no-ai-patching",
    ]
    if mode is not None:
        arguments.extend(["--mode", mode])

    result = CliRunner().invoke(app, arguments)

    assert result.exit_code == 0, result.output
    assert len(commands) == 3  # clone, pinned ref checkout, modernization
    assert commands[1][-2:] == ["--quiet", "v2.6.2"]
    command = commands[-1]
    assert "--profile" not in command
    assert "--apply" in command
    for flag, value in [
        ("--mode", mode or "recommended"),
        ("--target-java", "21"),
        ("--repository", str(output / "repositories" / "first")),
        ("--max-cycles", "7"),
        ("--repair-backend", "codex"),
        ("--coding-agent-model", "test-model"),
        ("--coding-agent-permissions", "inherit"),
        ("--repair-mode", "disabled"),
    ]:
        assert command[command.index(flag) + 1] == value
    summary = json.loads((output / "summary.json").read_text())
    assert summary["mode"] == (mode or "recommended")
    assert summary["target_java"] == 21
    assert summary["profile"] is None
    assert summary["profiles"] == []
    assert summary["jobs"] == 2
    assert len(summary["projects"]) == 1
    project = summary["projects"][0]
    assert project["id"] == "first"
    assert project["status"] == "completed"
    assert project["result_revision"] == "abc123"
    assert project["profile_stages"] == []
    assert project["profile_completed"] is None
    assert project["profile_cycles"] is None
    assert "Java 21" in result.output


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--mode", "full"], "requires --target-java"),
        (["--mode", "unknown", "--target-java", "21"], "Invalid value"),
        (["--target-java", "7"], "Invalid value"),
        (["--target-java", "21", "--profile", "spring-boot-3.5-java-21"], "conflicts"),
        (
            ["--mode", "full", "--target-java", "21", "--profile", "spring-boot-3.5-java-21"],
            "conflicts",
        ),
        (["--mode", "full", "--profile", "spring-boot-3.5-java-21"], "conflicts"),
    ],
)
def test_run_corpus_rejects_invalid_modernization_before_cloning(
    tmp_path: Path, monkeypatch: Any, arguments: list[str], message: str
) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    commands: list[list[str]] = []
    monkeypatch.setattr(
        CorpusRunner,
        "_execute",
        staticmethod(lambda command, log, **kwargs: (commands.append(command) or 0, None)),
    )

    result = CliRunner().invoke(app, ["run-corpus", str(corpus_path), *arguments])

    assert result.exit_code == 2
    assert message in result.output
    assert commands == []


@pytest.mark.parametrize(("exit_code", "status"), [(1, "failed"), (None, "timed-out")])
def test_run_corpus_records_unsuccessful_modernization_for_retry(
    tmp_path: Path, monkeypatch: Any, exit_code: int | None, status: str
) -> None:
    corpus_path = _corpus(tmp_path / "corpus.yaml")
    output = tmp_path / "output"

    def execute(command: list[str], log: Any, *, timeout: int) -> tuple[int | None, str | None]:
        return (exit_code, "conversion did not complete") if "run" in command else (0, None)

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: "abc123"))
    result = CliRunner().invoke(
        app,
        [
            "run-corpus",
            str(corpus_path),
            "--mode",
            "full",
            "--target-java",
            "21",
            "--output-directory",
            str(output),
        ],
    )

    assert result.exit_code == 1, result.output
    project = json.loads((output / "summary.json").read_text())["projects"][0]
    assert project["status"] == status
    assert project["exit_code"] == exit_code
    assert project["error"] == "conversion did not complete"
    assert load_failed_project_ids(output) == frozenset({"second"})


@pytest.mark.parametrize(
    "options",
    [
        {"mode": "full"},
        {"mode": "unknown", "target_java": 21},
        {"target_java": 7},
        {"target_java": 21, "profile": "profile"},
        {"mode": "full", "target_java": 21, "profiles": ["profile"]},
    ],
)
def test_corpus_runner_rejects_invalid_target_options(
    tmp_path: Path, options: dict[str, Any]
) -> None:
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    with pytest.raises(ValueError):
        CorpusRunner(corpus, tmp_path / "output", **options)


def _modernization_result(status="needs_review"):
    return {
        "plan_id": "a" * 32,
        "status": status,
        "cycles": 2,
        "message": "Full-mode obligations remain unresolved",
        "limitations": ["Sonar findings detail is incomplete"],
        "objectives": [{"id": "security", "status": "pending"}],
        "followup_plans": ["b" * 32],
        "findings": [{"rule": "java:S1452", "status": "needs_review", "reason": "Human review"}],
    }


@pytest.mark.parametrize("jobs", [1, 2])
@pytest.mark.parametrize(
    ("status", "exit_code"), [("needs_review", 1), ("completed", 0), ("failed", 1)]
)
def test_corpus_retains_typed_modernization_outcome(tmp_path, monkeypatch, jobs, status, exit_code):
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    payload = _modernization_result(status)
    messages = []

    def execute(command, log, *, timeout):
        if "run" in command:
            if "--result-json" in command:
                Path(command[command.index("--result-json") + 1]).write_text(json.dumps(payload))
            log.write("Human progress and unrelated {JSON} must not be parsed\n")
            return exit_code, None
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda _: "abc123"))
    result = CorpusRunner(
        corpus, tmp_path / "out", mode="full", target_java=21, jobs=jobs, progress=messages.append
    ).run([corpus.projects[1]])
    project = result.projects[0]
    assert project.status == status
    assert project.modernization_result.model_dump() == payload
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert summary["projects"][0]["modernization_result"] == payload
    assert any(payload["message"] in message for message in messages)
    assert load_failed_project_ids(tmp_path / "out") == (
        frozenset() if status == "completed" else frozenset({"second"})
    )


@pytest.mark.parametrize(
    ("payload", "exit_code", "process_error", "status"),
    [
        (None, 0, None, "failed"),
        ("{invalid", 0, None, "failed"),
        ('{"status":"completed"}', 0, None, "failed"),
        (json.dumps(_modernization_result("unknown")), 0, None, "failed"),
        (json.dumps(_modernization_result("completed")), 1, None, "failed"),
        (json.dumps(_modernization_result()), 0, None, "failed"),
        (json.dumps(_modernization_result()), -9, None, "failed"),
        (json.dumps(_modernization_result()), 1, "process error", "failed"),
        (json.dumps(_modernization_result()), None, "command timed out", "timed-out"),
    ],
)
def test_corpus_rejects_missing_invalid_or_conflicting_results(
    tmp_path, monkeypatch, payload, exit_code, process_error, status
):
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))

    def execute(command, log, *, timeout):
        if "run" in command:
            if payload is not None and "--result-json" in command:
                Path(command[command.index("--result-json") + 1]).write_text(payload)
            return exit_code, process_error
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda _: "abc123"))
    project = (
        CorpusRunner(corpus, tmp_path / "out", target_java=21).run([corpus.projects[1]]).projects[0]
    )
    assert project.status == status
    assert project.modernization_result is None
    assert project.error
    if process_error:
        assert project.error == process_error


def test_corpus_removes_stale_result_before_child_starts(tmp_path, monkeypatch):
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    result_file = tmp_path / "out" / "results" / "second.json"
    result_file.parent.mkdir(parents=True)
    result_file.write_text(json.dumps(_modernization_result()))

    def execute(command, log, *, timeout):
        if "run" in command:
            assert not result_file.exists()
            return 1, None
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda _: "abc123"))
    project = (
        CorpusRunner(corpus, tmp_path / "out", target_java=21).run([corpus.projects[1]]).projects[0]
    )
    assert project.status == "failed"
    assert project.modernization_result is None


def test_corpus_cli_reports_review_separately_from_failure(tmp_path, monkeypatch):
    corpus_path = _corpus(tmp_path / "corpus.yaml")

    def execute(command, log, *, timeout):
        if "run" in command:
            if "--result-json" in command:
                Path(command[command.index("--result-json") + 1]).write_text(
                    json.dumps(_modernization_result())
                )
            return 1, None
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda _: "abc123"))
    result = CliRunner().invoke(
        app,
        [
            "run-corpus",
            str(corpus_path),
            "--target-java",
            "21",
            "--output-directory",
            str(tmp_path / "out"),
        ],
    )
    assert result.exit_code == 1
    assert "needs_review: 1" in result.output
    assert "failed: 0" in result.output
    assert "timed-out: 0" in result.output
    assert "Full-mode obligations remain unresolved" in result.output


def test_corpus_manifest_is_relative_to_definition_and_forwarded(tmp_path, monkeypatch):
    directory = tmp_path / "definitions"
    directory.mkdir()
    corpus_path = _corpus(directory / "corpus.yaml")
    corpus_path.write_text(
        corpus_path.read_text().replace(
            "    name: First", "    verification_manifest: checks/first.yaml\n    name: First"
        )
    )
    corpus = load_corpus(corpus_path)
    manifest = directory / "checks" / "first.yaml"
    assert corpus.projects[0].verification_manifest == manifest
    assert corpus.projects[1].verification_manifest is None
    commands = []

    def execute(command, log, *, timeout):
        commands.append(command)
        if "--result-json" in command:
            Path(command[command.index("--result-json") + 1]).write_text(
                json.dumps(_modernization_result("completed"))
            )
        return 0, None

    monkeypatch.setattr(CorpusRunner, "_execute", staticmethod(execute))
    monkeypatch.setattr(CorpusRunner, "_revision", staticmethod(lambda repository: "abc123"))
    result = CorpusRunner(corpus, tmp_path / "run", target_java=21).run(corpus.projects)
    assert all(project.status == "completed" for project in result.projects)
    children = [command for command in commands if "--result-json" in command]
    assert children[0][children[0].index("--verification-manifest") + 1] == str(manifest)
    assert "--verification-manifest" not in children[1]


def test_corpus_profile_rejects_verification_manifest(tmp_path):
    corpus = load_corpus(_corpus(tmp_path / "corpus.yaml"))
    corpus.projects[0] = corpus.projects[0].model_copy(
        update={"verification_manifest": tmp_path / "checks.yaml"}
    )
    with pytest.raises(ValueError, match=r"verification.*modernization"):
        CorpusRunner(corpus, tmp_path / "run", profile="anything")
