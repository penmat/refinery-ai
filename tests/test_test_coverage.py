import json
import os
import time
from pathlib import Path

import pytest

from refinery_ai.models import BuildSystem, DiscoverySnapshot, Module


def snapshot(root: Path, *modules: str, system=BuildSystem.MAVEN) -> DiscoverySnapshot:
    return DiscoverySnapshot(
        repository=root,
        build_system=system,
        build_files=[Path(m) / "pom.xml" for m in modules],
        modules=[Module(name=m, path=Path(m), java_files=1) for m in modules],
    )


def report(root: Path, module=".", *, lines=(38, 62), branches=(62, 38)) -> Path:
    path = root / module / "target/site/jacoco/jacoco.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    now = time.time_ns() // 1_000_000
    path.write_text(
        '<report name="fixture">'
        f'<sessioninfo id="test" start="{now}" dump="{now}"/>'
        '<package name="sample">'
        '<counter type="LINE" missed="999" covered="999"/></package>'
        f'<counter type="LINE" missed="{lines[0]}" covered="{lines[1]}"/>'
        f'<counter type="BRANCH" missed="{branches[0]}" covered="{branches[1]}"/>'
        "</report>"
    )
    return path


def test_reads_report_totals_without_counting_nested_counters(tmp_path):
    from refinery_ai.test_coverage import collect_coverage

    started = time.time_ns()
    report(tmp_path)
    result = collect_coverage(snapshot(tmp_path, "."), started)
    assert result.status == "available"
    assert result.line_percent == 62
    assert result.branch_percent == 38


def test_weights_modules_and_ignores_aggregate_report(tmp_path):
    from refinery_ai.test_coverage import collect_coverage

    started = time.time_ns()
    report(tmp_path, "a", lines=(1, 1), branches=(0, 2))
    report(tmp_path, "b", lines=(9, 89), branches=(98, 0))
    report(tmp_path, "aggregate", lines=(0, 900), branches=(0, 900))
    result = collect_coverage(snapshot(tmp_path, "a", "b"), started)
    assert result.line_percent == 90
    assert result.branch_percent == 2


def test_zero_coverage_is_distinct_from_no_measurable_branches(tmp_path):
    from refinery_ai.test_coverage import collect_coverage

    started = time.time_ns()
    report(tmp_path, lines=(10, 0), branches=(0, 0))
    result = collect_coverage(snapshot(tmp_path, "."), started)
    assert result.status == "available"
    assert result.line_percent == 0
    assert result.branch_percent is None
    assert "branch" in result.reason.lower()


@pytest.mark.parametrize("invalid", ["missing", "malformed", "stale", "symlink", "negative"])
def test_unavailable_reports_never_become_zero_or_partial_totals(tmp_path, invalid):
    from refinery_ai.test_coverage import collect_coverage

    started = time.time_ns()
    report(tmp_path, "a")
    path = report(tmp_path, "b")
    if invalid == "missing":
        path.unlink()
    elif invalid == "malformed":
        path.write_text("<broken")
    elif invalid == "negative":
        report(tmp_path, "b", lines=(-1, 100))
    elif invalid == "stale":
        os.utime(path, ns=(1, 1))
    else:
        path.unlink()
        path.symlink_to(tmp_path / "a/target/site/jacoco/jacoco.xml")
    result = collect_coverage(snapshot(tmp_path, "a", "b"), started)
    assert result.status == "unavailable"
    assert result.line_percent is None and result.branch_percent is None
    assert result.reason


def test_module_paths_cannot_escape_workspace(tmp_path):
    from refinery_ai.test_coverage import collect_coverage

    result = collect_coverage(snapshot(tmp_path, "../elsewhere"), 0)
    assert result.status == "unavailable"


def test_maven_instruments_only_selected_invocation_and_preserves_wrapper(tmp_path):
    from refinery_ai.test_coverage import prepare_coverage

    root = tmp_path / "app"
    root.mkdir()
    pom = root / "pom.xml"
    pom.write_text("<project><properties><argLine>-Xmx512m</argLine></properties></project>")
    original = ["sh", "./app/mvnw", "-f", "app/pom.xml", "clean", "test"]
    before = pom.read_bytes()
    with prepare_coverage(snapshot(tmp_path, "app"), original) as invocation:
        assert invocation.command[:5] == ["sh", "./app/mvnw", "-f", "app/pom.xml", "clean"]
        assert invocation.command[5].endswith(":prepare-agent")
        assert invocation.command[6:] == ["test", "-Djacoco.append=true"]
        assert invocation.report_command[:4] == ["sh", "./app/mvnw", "-f", "app/pom.xml"]
        assert invocation.report_command[4].endswith(":report")
        assert "test" not in invocation.report_command
    assert original == ["sh", "./app/mvnw", "-f", "app/pom.xml", "clean", "test"]
    assert pom.read_bytes() == before


def test_maven_uses_bound_project_agent_and_explicitly_generates_report(tmp_path):
    from refinery_ai.test_coverage import prepare_coverage

    (tmp_path / "pom.xml").write_text(
        '<project xmlns="http://maven.apache.org/POM/4.0.0"><build><plugins>'
        "<plugin><groupId>org.jacoco</groupId><artifactId>jacoco-maven-plugin</artifactId>"
        "<version>0.8.7</version><executions><execution><goals><goal>prepare-agent</goal>"
        "</goals></execution></executions></plugin></plugins></build></project>"
    )
    command = ["./mvnw", "clean", "test"]
    with prepare_coverage(snapshot(tmp_path, "."), command) as invocation:
        assert invocation.command == command
        assert invocation.report_command[:1] == ["./mvnw"]
        assert invocation.report_command[1] == "org.jacoco:jacoco-maven-plugin:report"


def test_unrelated_nested_pom_does_not_disable_root_instrumentation(tmp_path):
    from refinery_ai.test_coverage import prepare_coverage

    (tmp_path / "pom.xml").write_text("<project/>")
    example = tmp_path / "example"
    example.mkdir()
    (example / "pom.xml").write_text(
        "<project><build><plugins><plugin><groupId>org.jacoco</groupId>"
        "<artifactId>jacoco-maven-plugin</artifactId><executions><execution><goals>"
        "<goal>prepare-agent</goal></goals></execution></executions></plugin>"
        "</plugins></build></project>"
    )
    with prepare_coverage(
        snapshot(tmp_path, ".", "example"), ["mvn", "clean", "test"]
    ) as invocation:
        assert any(arg.endswith(":prepare-agent") for arg in invocation.command)


def test_native_retry_can_report_coverage_from_an_inherited_agent(tmp_path):
    from refinery_ai.models import VerificationResult
    from refinery_ai.test_coverage import run_test_coverage

    command = ["mvn", "clean", "test"]

    def verify(args):
        if any(arg.endswith(":report") for arg in args):
            report(tmp_path)
        return VerificationResult(
            command=args,
            exit_code=int(any(arg.endswith(":prepare-agent") for arg in args)),
            duration_seconds=0,
        )

    result, reading = run_test_coverage(snapshot(tmp_path, "."), command, verify)

    assert result.green
    assert reading.line_percent == 62


def test_final_verification_runs_nested_maven_commands_from_repository(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from refinery_ai.config import Settings
    from refinery_ai.jdks import JdkResolver
    from refinery_ai.models import VerificationResult
    from refinery_ai.modernization.runner import ModernizationRunner

    project = snapshot(tmp_path, "app")
    monkeypatch.setattr("refinery_ai.discovery.discover", lambda root: project)
    monkeypatch.setattr(JdkResolver, "environment", lambda self, version: None)

    def verify(repository, command, **kwargs):
        assert repository == tmp_path
        assert command[1:3] == ["-f", "app/pom.xml"]
        if any(arg.endswith(":report") for arg in command):
            report(tmp_path, "app")
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    monkeypatch.setattr("refinery_ai.verification.verify", verify)
    runner = ModernizationRunner(tmp_path, Settings())
    green, reading = runner.verify_final(SimpleNamespace(requested_jdk=21))

    assert green
    assert reading.line_percent == 62


def test_gradle_configuration_is_temporary_and_forces_fresh_test_execution(tmp_path):
    from refinery_ai.test_coverage import prepare_coverage

    build = tmp_path / "build.gradle"
    build.write_text("plugins { id 'java' }\n")
    original = ["./gradlew", "test"]
    with prepare_coverage(
        snapshot(tmp_path, ".", system=BuildSystem.GRADLE), original
    ) as invocation:
        assert invocation.command[:2] == original
        assert "--rerun-tasks" in invocation.command
        script = Path(invocation.command[invocation.command.index("--init-script") + 1])
        assert script.is_file()
        assert invocation.report_command is None
    assert not script.exists()
    assert original == ["./gradlew", "test"]
    assert build.read_text() == "plugins { id 'java' }\n"


@pytest.mark.parametrize(
    "command", [["custom", "test"], ["mvn", "verify"], ["mvn", "test", "-DskipTests"]]
)
def test_custom_or_skipped_test_commands_are_explicitly_unsupported(tmp_path, command):
    from refinery_ai.test_coverage import CoverageUnavailable, prepare_coverage

    with pytest.raises(CoverageUnavailable), prepare_coverage(snapshot(tmp_path, "."), command):
        pytest.fail("Unsupported command accepted")


def coverage_context(root, verifier, *, run_id="a" * 32, parent_id="b" * 32):
    from test_migration_events import state

    from refinery_ai.migrations.events import MigrationReporter
    from refinery_ai.migrations.execution_context import MigrationExecutionContext
    from refinery_ai.migrations.execution_state import MigrationRequest
    from refinery_ai.migrations.run_store import MigrationRunStore
    from refinery_ai.migrations.runner import MigrationRunner
    from refinery_ai.monitor.recording import InvocationContext
    from refinery_ai.planning_artifacts import MigrationPlanStore

    value = state(root).model_copy(update={"run_id": run_id})
    value.plan.snapshot = snapshot(root, ".")
    store = MigrationRunStore(root, Path(".refinery"), run_id)
    runner = MigrationRunner(MigrationPlanStore(root), build_verifier=verifier)
    ctx = MigrationExecutionContext(runner, MigrationRequest(apply=True), store)
    ctx.reporter = MigrationReporter(
        store.journal, None, parent=InvocationContext(parent_id, "parent-execution")
    )
    return ctx, value


def test_baseline_collects_once_across_attempts_children_and_reconstructed_context(tmp_path):
    from refinery_ai.migrations.baseline import _build
    from refinery_ai.models import VerificationResult
    from refinery_ai.monitor.journals import JournalCatalog

    commands = []

    def verifier(repository, command, **kwargs):
        commands.append(command)
        if any(arg.endswith(":report") for arg in command):
            report(repository)
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    plain = ["mvn", "clean", "test"]
    ctx, value = coverage_context(tmp_path, verifier)
    try:
        assert _build(ctx, value, tmp_path, plain, 8).green
        assert _build(ctx, value, tmp_path, plain, 11).green
    finally:
        ctx.reporter.close()
    # A later child or a reconstructed/resumed execution shares its parent's claim.
    ctx, value = coverage_context(tmp_path, verifier, run_id="c" * 32)
    try:
        assert _build(ctx, value, tmp_path, plain, 17).green
    finally:
        ctx.reporter.close()
    assert sum(any(a.endswith(":prepare-agent") for a in c) for c in commands) == 1
    assert commands[-2:] == [plain, plain]
    run = JournalCatalog(tmp_path, Path(".refinery")).snapshot("a" * 32)
    assert run.run.initial_test_coverage.line_percent == 62
    assert run.run.initial_test_coverage.branch_percent == 38


@pytest.mark.parametrize("failure", ["tool", "test", "report", "interrupt", "unsupported"])
def test_failed_coverage_is_explicit_and_never_reinstrumented(tmp_path, failure):
    from refinery_ai.migrations.baseline import _build
    from refinery_ai.models import VerificationResult
    from refinery_ai.monitor.journals import JournalCatalog

    commands = []

    def verifier(repository, command, **kwargs):
        commands.append(command)
        if any(a.endswith(":prepare-agent") for a in command):
            if failure == "interrupt":
                raise KeyboardInterrupt()
            if failure in {"tool", "test"}:
                return VerificationResult(command=command, exit_code=1, duration_seconds=0)
        code = 1 if failure == "test" or any(a.endswith(":report") for a in command) else 0
        return VerificationResult(command=command, exit_code=code, duration_seconds=0)

    plain = ["custom", "test"] if failure == "unsupported" else ["mvn", "clean", "test"]
    ctx, value = coverage_context(tmp_path, verifier)
    try:
        if failure == "interrupt":
            with pytest.raises(KeyboardInterrupt):
                _build(ctx, value, tmp_path, plain, 8)
        else:
            result = _build(ctx, value, tmp_path, plain, 8)
            assert result.green == (failure != "test")
    finally:
        ctx.reporter.close()
    ctx, value = coverage_context(tmp_path, verifier)
    try:
        _build(ctx, value, tmp_path, plain, 11)
    finally:
        ctx.reporter.close()
    instrumented = [c for c in commands if any(a.endswith(":prepare-agent") for a in c)]
    assert len(instrumented) == (0 if failure == "unsupported" else 1)
    assert commands[-1] == plain
    run = JournalCatalog(tmp_path, Path(".refinery")).snapshot("a" * 32)
    assert run.run.initial_test_coverage.status == "unavailable"
    assert run.run.initial_test_coverage.line_percent is None
    assert run.run.initial_test_coverage.reason


def test_torn_claim_consumes_attempt_but_new_parent_gets_its_own_attempt(tmp_path):
    from refinery_ai.test_coverage import InitialCoverageStore

    store = InitialCoverageStore(tmp_path, "a" * 32)
    assert store.claim()
    store.path().write_text('{"status":')
    resumed = InitialCoverageStore(tmp_path, "a" * 32)
    assert not resumed.claim()
    assert resumed.load().status == "unavailable"
    assert InitialCoverageStore(tmp_path, "b" * 32).claim()


def test_coverage_record_write_failure_does_not_fail_green_tests(tmp_path, monkeypatch):
    from refinery_ai.migrations.baseline import _build
    from refinery_ai.models import VerificationResult
    from refinery_ai.test_coverage import InitialCoverageStore

    def verifier(repository, command, **kwargs):
        if any(arg.endswith(":report") for arg in command):
            report(repository)
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    def fail_save(self, result):
        raise OSError("disk full")

    monkeypatch.setattr(InitialCoverageStore, "save", fail_save)
    ctx, value = coverage_context(tmp_path, verifier)
    try:
        assert _build(ctx, value, tmp_path, ["mvn", "clean", "test"], 8).green
    finally:
        ctx.reporter.close()


def test_historical_parent_baseline_is_not_instrumented_retroactively(tmp_path):
    from refinery_ai.migrations.baseline import _build
    from refinery_ai.models import VerificationResult
    from refinery_ai.monitor.journals import JournalCatalog

    commands = []

    def verifier(repository, command, **kwargs):
        commands.append(command)
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    old, old_state = coverage_context(tmp_path, verifier)
    old.reporter.emit("baseline_build", "completed", old_state, "before-feature")
    old.reporter.close()
    ctx, value = coverage_context(tmp_path, verifier, run_id="c" * 32)
    try:
        assert _build(ctx, value, tmp_path, ["mvn", "clean", "test"], 17).green
    finally:
        ctx.reporter.close()
    assert commands == [["mvn", "clean", "test"]]
    saved = JournalCatalog(tmp_path, Path(".refinery")).snapshot("c" * 32)
    assert saved.run.initial_test_coverage.status == "unavailable"


def test_branchless_module_contributes_zero_branches_to_combined_total(tmp_path):
    from refinery_ai.test_coverage import collect_coverage

    report(tmp_path, "branching", lines=(0, 10), branches=(1, 1))
    path = report(tmp_path, "straight", lines=(0, 10))
    path.write_text(
        path.read_text().replace('<counter type="BRANCH" missed="62" covered="38"/>', "")
    )
    reading = collect_coverage(snapshot(tmp_path, "branching", "straight"), 0)
    assert reading.line_percent == 100
    assert reading.branch_percent == 50


def test_unknown_xml_encoding_keeps_green_baseline_and_reports_unavailable(tmp_path):
    from refinery_ai.migrations.baseline import _build
    from refinery_ai.models import VerificationResult
    from refinery_ai.monitor.journals import JournalCatalog

    def verifier(repository, command, **kwargs):
        if any(arg.endswith(":report") for arg in command):
            path = report(repository)
            path.write_bytes(b'<?xml version="1.0" encoding="unknown-encoding"?><report/>')
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    ctx, value = coverage_context(tmp_path, verifier)
    try:
        assert _build(ctx, value, tmp_path, ["mvn", "clean", "test"], 8).green
    finally:
        ctx.reporter.close()
    reading = (
        JournalCatalog(tmp_path, Path(".refinery")).snapshot("a" * 32).run.initial_test_coverage
    )
    assert reading.status == "unavailable"


def test_unrelated_corrupt_journal_does_not_disable_new_coverage(tmp_path):
    from refinery_ai.migrations.baseline import _build
    from refinery_ai.models import VerificationResult
    from refinery_ai.monitor.journals import JournalCatalog

    def verifier(repository, command, **kwargs):
        if any(arg.endswith(":report") for arg in command):
            report(repository)
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    ctx, value = coverage_context(tmp_path, verifier)
    (ctx.store.state_root / "migration-events" / ("d" * 32 + ".jsonl")).write_text("broken\n")
    try:
        assert _build(ctx, value, tmp_path, ["mvn", "clean", "test"], 8).green
    finally:
        ctx.reporter.close()
    reading = (
        JournalCatalog(tmp_path, Path(".refinery")).snapshot("a" * 32).run.initial_test_coverage
    )
    assert reading.status == "available"


@pytest.mark.parametrize("missing_module", [False, True])
def test_gradle_uses_complete_invocation_manifest_for_central_subprojects(tmp_path, missing_module):
    from refinery_ai.models import VerificationResult
    from refinery_ai.test_coverage import run_test_coverage

    def verifier(command):
        if "--init-script" in command:
            script = Path(command[command.index("--init-script") + 1])
            paths = []
            for module, lines in [("a", (10, 90)), ("b", (90, 10))]:
                path = tmp_path / module / "build/reports/refinery-initial-coverage.xml"
                paths.append(str(path))
                if missing_module and module == "b":
                    continue
                source = report(tmp_path, module, lines=lines)
                path.parent.mkdir(parents=True, exist_ok=True)
                source.replace(path)
            script.with_name("reports.json").write_text(json.dumps(paths))
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    # Neither subproject needs its own build.gradle; static discovery has no source modules.
    result, reading = run_test_coverage(
        snapshot(tmp_path, system=BuildSystem.GRADLE), ["gradle", "test"], verifier
    )
    assert result.green
    assert reading.status == ("unavailable" if missing_module else "available")
    assert reading.line_percent == (None if missing_module else 50)


def test_flat_overlapping_reports_are_not_counted_twice(tmp_path):
    from refinery_ai.test_coverage import collect_coverage

    for module in ("a", "b"):
        path = report(tmp_path, module)
        path.write_text(
            path.read_text().replace(
                '<package name="sample">', '<package name="sample"><class name="sample/Shared"/>'
            )
        )
    assert collect_coverage(snapshot(tmp_path, "a", "b"), 0).status == "unavailable"


def test_fresh_xml_with_old_execution_sessions_is_unavailable(tmp_path):
    from refinery_ai.test_coverage import collect_coverage

    started = time.time_ns()
    path = report(tmp_path)
    path.write_text(
        path.read_text().replace(
            '<sessioninfo id="test"',
            '<sessioninfo id="old" start="1" dump="2"/><sessioninfo id="test"',
        )
    )
    assert collect_coverage(snapshot(tmp_path, "."), started).status == "unavailable"


@pytest.mark.parametrize("payload", ["[]\n", '{"child_run_id": []}\n'])
def test_invalid_related_history_does_not_prevent_baseline_verification(tmp_path, payload):
    from refinery_ai.migrations.baseline import _build
    from refinery_ai.models import VerificationResult

    commands = []

    def verifier(repository, command, **kwargs):
        commands.append(command)
        return VerificationResult(command=command, exit_code=0, duration_seconds=0)

    ctx, value = coverage_context(tmp_path, verifier)
    parent = ctx.store.state_root / "modernization-events" / ("b" * 32 + ".jsonl")
    parent.parent.mkdir(parents=True)
    parent.write_text(payload)
    try:
        assert _build(ctx, value, tmp_path, ["mvn", "clean", "test"], 8).green
    finally:
        ctx.reporter.close()
    assert commands == [["mvn", "clean", "test"]]
