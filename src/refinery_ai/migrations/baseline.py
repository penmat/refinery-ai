"""Baseline preparation and JDK verification operations for the migration graph."""

import contextlib
import json
import time
from pathlib import Path
from uuid import uuid4

from refinery_ai.jdks import baseline_java_candidates, project_runtime_java, recipe_target_java
from refinery_ai.migrations.events import read_migration_events
from refinery_ai.migrations.execution_context import MigrationExecutionContext
from refinery_ai.migrations.execution_state import (
    BaselineReceipt,
    MigrationExecutionState,
    RunManifest,
)
from refinery_ai.migrations.run_store import safe_owned_path
from refinery_ai.migrations.worktrees import GitWorktreeManager
from refinery_ai.models import VerificationResult
from refinery_ai.monitor.models import MonitorEvent
from refinery_ai.monitor.recording import current_invocation
from refinery_ai.test_coverage import (
    InitialCoverageStore,
    InitialTestCoverage,
    run_initial_coverage,
    unavailable,
)


def prepare_run(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    total = len(state.plan.steps)
    ctx.progress(
        f"Reading plan {state.plan.plan_id} ... about to run {total} migration"
        + ("s" if total != 1 else "")
        + "."
    )
    state.current_java = project_runtime_java(state.plan.snapshot.java_version)
    required = {
        value
        for value in [
            state.current_java,
            *(recipe_target_java(step.recipe) for step in state.plan.steps),
        ]
        if value is not None
    }
    if ctx.runner.jdk_resolver is not None:
        for major in sorted(required):
            ctx.runner._jdk_environments[major] = ctx.runner.jdk_resolver.environment(major) or {}
    if state.apply:
        ctx.progress("Preparing isolated migration worktrees ...")
        ctx.worktrees = (
            GitWorktreeManager(
                ctx.runner.store.repository,
                ctx.runner.store.state_directory,
                state.run_id,
                state.plan.plan_id,
            )
            if ctx.runner.worktree_factory is GitWorktreeManager
            else ctx.runner.worktree_factory(
                ctx.runner.store.repository,
                ctx.runner.store.state_directory,
                state.run_id,
                state.plan.plan_id,
            )
        )
        state.starting_revision = ctx.worktrees.start()
        state.current_revision = state.starting_revision
        assert ctx.store is not None
        ctx.store.create(
            RunManifest(
                run_id=state.run_id,
                repository=ctx.runner.store.repository,
                state_directory=ctx.runner.store.state_directory,
                plan=state.plan,
                starting_revision=state.starting_revision,
                policy=ctx.policy(),
                publish=state.publish,
                profile_checkpoint=ctx.profile_checkpoint,
            )
        )
        ctx.store.save_generation(0)


def _build(
    ctx: MigrationExecutionContext,
    state: MigrationExecutionState,
    repository: Path,
    command: list[str],
    java: int | None,
) -> VerificationResult:
    metadata = state.model_copy(update={"current_java": java})
    execution = uuid4().hex
    started = time.monotonic()
    coverage = None
    coverage_store = None
    claimed = False
    if ctx.store is not None:
        parent = (ctx.reporter.parent if ctx.reporter else None) or current_invocation.get()
        historical_parent = (
            next((e.parent_run_id for e in ctx.reporter.history if e.parent_run_id), None)
            if ctx.reporter
            else None
        )
        scope = parent.run_id if parent else historical_parent or state.run_id
        try:
            coverage_store = InitialCoverageStore(ctx.store.state_root, scope)
            claimed = coverage_store.claim()
            if claimed:
                previous = _previous_coverage(ctx.store.state_root, scope)
                if previous is not None:
                    coverage_store.save(previous)
                    claimed = False
            coverage = (
                InitialTestCoverage(status="pending", reason="Collecting initial test coverage.")
                if claimed
                else coverage_store.load()
            )
        except (OSError, ValueError):
            coverage_store = None
            claimed = False
            coverage = unavailable("Initial coverage could not be recorded safely.")
    if ctx.reporter is not None:
        ctx.reporter.emit(
            "baseline_build", "started", metadata, execution, initial_test_coverage=coverage
        )

    def run(build_command: list[str]) -> VerificationResult:
        return ctx.runner.build_verifier(
            repository,
            build_command,
            timeout=ctx.runner.timeout,
            output_limit=ctx.runner.output_limit,
            environment=ctx.environment(java),
        )

    try:
        if claimed:
            result, coverage = run_initial_coverage(
                state.plan.snapshot.model_copy(update={"repository": repository}), command, run
            )
            assert coverage_store is not None
            try:
                coverage_store.save(coverage)
            except (OSError, ValueError):
                coverage = unavailable("The initial coverage result could not be saved.")
        else:
            result = run(command)
        if ctx.reporter is not None:
            ctx.reporter.emit(
                "baseline_build",
                "completed",
                metadata,
                execution,
                duration=time.monotonic() - started,
                outcome="verification_passed" if result.green else "verification_failed",
                initial_test_coverage=coverage,
            )
        return result
    except BaseException as error:
        if claimed:
            coverage = unavailable("Initial coverage collection was interrupted or failed.")
            if coverage_store is not None:
                with contextlib.suppress(OSError, ValueError):
                    coverage_store.save(coverage)
        if ctx.reporter is not None:
            with contextlib.suppress(Exception):
                ctx.reporter.emit(
                    "baseline_build",
                    "cancelled" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "failed",
                    metadata,
                    execution,
                    initial_test_coverage=coverage,
                )
        raise


def _previous_coverage(state_root: Path, scope: str) -> InitialTestCoverage | None:
    """Do not instrument later tests when resuming runs created before this feature."""
    directory = safe_owned_path(state_root, "migration-events")
    related = {scope}
    for kind in ("profile", "modernization"):
        parent = safe_owned_path(state_root, f"{kind}-events/{scope}.jsonl")
        if parent.is_file():
            for line in parent.read_bytes().splitlines():
                record = MonitorEvent.model_validate_json(line)
                if record.child_run_id:
                    related.add(record.child_run_id)
    paths = []
    for candidate in directory.glob("*.jsonl"):
        try:
            path = safe_owned_path(state_root, f"migration-events/{candidate.name}")
            with path.open("rb") as stream:
                first = json.loads(stream.readline(1024 * 1024 + 1))
            if candidate.stem in related or first.get("parent_run_id") == scope:
                paths.append(path)
        except (OSError, ValueError, AttributeError):
            if candidate.stem in related:
                raise ValueError("Initial coverage history is unreadable") from None
    baseline_events = [
        event
        for path in paths
        for event in read_migration_events(path)
        if event.phase == "baseline_build" and (event.parent_run_id or event.run_id) == scope
    ]
    baseline_events.sort(key=lambda event: event.timestamp)
    for event in baseline_events:
        if event.initial_test_coverage and event.initial_test_coverage.status != "pending":
            return event.initial_test_coverage
    if baseline_events:
        return unavailable(
            "The initial baseline has already run without a recorded coverage result."
        )
    return None


def verify_baseline(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    assert ctx.worktrees is not None and state.starting_revision is not None
    if (
        ctx.request.trusted_baseline_revision == state.starting_revision
        and ctx.request.trusted_baseline_java is not None
    ):
        state.current_java = ctx.request.trusted_baseline_java
        state.baseline_verification = VerificationResult(
            command=["refinery", "verified-checkpoint"],
            exit_code=0,
            stdout=(
                f"Reused verified checkpoint {state.starting_revision} "
                f"with JDK {state.current_java}"
            ),
            duration_seconds=0,
        )
        ctx.progress(
            "Reusing the previous cycle's verified checkpoint; skipping baseline build ..."
        )
    else:
        workspace = ctx.worktrees.create_baseline(state.starting_revision)
        snapshot = state.plan.snapshot.model_copy(update={"repository": workspace.path})
        command = ctx.runner.build_command(snapshot)
        if command is None:
            ctx.progress("Baseline cannot be verified: unknown build system")
            ctx.worktrees.rollback(workspace)
            state.status = "failed"
            return
        candidates = baseline_java_candidates(
            state.plan.snapshot.java_version, [step.recipe for step in state.plan.steps]
        )
        attempts = []
        if ctx.runner.jdk_resolver is None or not candidates:
            ctx.progress("Verifying baseline before Migration 1 ...")
            state.baseline_verification = _build(
                ctx, state, workspace.path, command, state.current_java
            )
        else:
            for major in candidates:
                try:
                    ctx.environment(major)
                except RuntimeError as error:
                    ctx.progress(f"Cannot try baseline with JDK {major}: {error}")
                    continue
                ctx.progress(
                    f"Verifying baseline before Migration 1 with installed JDK {major} ..."
                )
                candidate = _build(ctx, state, workspace.path, command, major)
                attempts.append((major, candidate))
                state.baseline_verification = candidate
                if candidate.green:
                    state.current_java = major
                    ctx.progress(f"Baseline verified with JDK {major}; using it for migrations ...")
                    break
                ctx.progress(f"Baseline failed with JDK {major}.")
        if state.baseline_verification is None:
            raise RuntimeError("No installed JDK was available for baseline verification")
        state.baseline_artifacts = ctx.worktrees.record_baseline(
            state.baseline_verification, attempts or None
        )
        ctx.worktrees.rollback(workspace)
        if not state.baseline_verification.green:
            ctx.progress(
                "Baseline build failed; no migrations were run. This is not a migration regression."
            )
            state.status = "failed"
    if state.baseline_verification is not None and state.baseline_verification.green:
        assert ctx.store is not None
        ctx.store.save_baseline(
            BaselineReceipt(
                revision=state.starting_revision,
                java=state.current_java,
                verification=state.baseline_verification,
                artifacts=state.baseline_artifacts,
            )
        )
