"""Recipe effects, verified checkpoints and publication for migration graph nodes."""

import json

from refinery_ai.agents.repair_snapshot import RepairSnapshot
from refinery_ai.jdks import recipe_target_java
from refinery_ai.migration_contracts import MigrationCapabilityError, MigrationContract
from refinery_ai.migrations.contract_verification import verification_satisfies, verify_contract
from refinery_ai.migrations.execution_context import MigrationExecutionContext
from refinery_ai.migrations.execution_state import (
    MigrationExecutionState,
    PublicationIntent,
    StepReceipt,
    WorkspaceState,
)
from refinery_ai.models import MigrationRun, RunStatus, StepResult, VerificationResult


def label(state: MigrationExecutionState) -> str:
    from refinery_ai.migrations.labels import migration_display_name

    return migration_display_name(state.plan.steps[state.index - 1])


def prepare_step(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    step = state.plan.steps[state.index - 1]
    ctx.progress(f"Running Migration {state.index}/{len(state.plan.steps)}: {label(state)}")
    state.workspace = None
    state.execution = state.build = state.candidate = None
    state.repairs = []
    state.accepted_repairs = []
    state.repair_review = None
    state.seen_review_findings.clear()
    state.stage_index = state.attempt = 0
    state.pending = False
    state.model_applied = state.retry_recipe = False
    state.execution_gaps = []
    state.failure_reason = state.failure_message = ""
    if step.execution_type not in ctx.runner.runners:
        ctx.progress(
            f"Migration {state.index}/{len(state.plan.steps)} "
            f"has an unsupported type: {label(state)}"
        )
        state.failure_message = f"Unsupported migration type: {label(state)}"
        return
    if ctx.worktrees is not None:
        assert state.current_revision is not None
        workspace = ctx.worktrees.create_step(state.index, state.current_revision)
        state.workspace = WorkspaceState(
            path=workspace.path,
            artifact_directory=workspace.artifact_directory,
            base_revision=workspace.base_revision,
        )


def execute_recipe(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    step = state.plan.steps[state.index - 1]
    snapshot = state.plan.snapshot
    if state.workspace is not None:
        snapshot = snapshot.model_copy(update={"repository": state.workspace.path})
    backup = RepairSnapshot.capture(snapshot.repository) if state.apply else None
    try:
        state.execution = ctx.runner.runners[step.execution_type].run(
            snapshot,
            step,
            apply=state.apply,
            timeout=ctx.runner.timeout,
            environment=ctx.environment(state.current_java),
        )
    except MigrationCapabilityError as error:
        if backup is not None:
            backup.restore()
        state.execution_gaps = [error.to_gap()]
        state.retry_recipe = True
        state.execution = VerificationResult(
            command=["refinery", "migration-capability"],
            exit_code=1,
            stderr=error.reason,
            duration_seconds=0,
            failure_kind="capability",
            unresolved_gaps=[error.capability],
        )
    finally:
        if backup is not None:
            backup.close()
    if state.execution.failure_kind == "capability":
        if not state.apply:
            state.failure_reason = "Migration requires code-agent support"
            state.failure_message = state.execution.stderr
        return
    if not state.execution.green:
        ctx.progress(f"Migration {state.index}/{len(state.plan.steps)} failed: {label(state)}")
        state.failure_reason = "Migration command failed"
        state.failure_message = f"Migration failed: {step.recipe}"


def verify_candidate(
    ctx: MigrationExecutionContext, state: MigrationExecutionState, *, review_repair: bool = False
) -> None:
    assert state.workspace is not None
    step = state.plan.steps[state.index - 1]
    snapshot = state.plan.snapshot.model_copy(update={"repository": state.workspace.path})
    if review_repair:
        ctx.progress(f"Verifying repair of review findings: {label(state)}")
    elif state.pending:
        stage = ctx.stages[state.stage_index]
        ctx.progress(f"Verifying {stage.name} repair {state.attempt}: {label(state)}")
    else:
        target = recipe_target_java(step.recipe)
        if target is not None and target != state.current_java:
            state.current_java = target
            if ctx.runner.jdk_resolver is not None:
                ctx.progress(f"Switching verification runtime to installed JDK {target} ...")
        ctx.progress(f"Verifying Migration {state.index}/{len(state.plan.steps)}: {label(state)}")
    if state.pending and state.retry_recipe:
        try:
            retried = ctx.runner.runners[step.execution_type].run(
                snapshot,
                step,
                apply=True,
                timeout=ctx.runner.timeout,
                environment=ctx.environment(state.current_java),
            )
        except MigrationCapabilityError as error:
            retried = VerificationResult(
                command=["refinery", "migration-capability"],
                exit_code=1,
                stderr=error.reason,
                duration_seconds=0,
                failure_kind="capability",
            )
        if not retried.green:
            state.candidate = retried
            return
        state.execution = retried
        state.retry_recipe = False
    command = ctx.runner.build_command(snapshot)
    if command is None:
        ctx.progress(
            f"Migration {state.index}/{len(state.plan.steps)} "
            "cannot be verified: unknown build system"
        )
        state.failure_reason = "Unknown build system"
        state.failure_message = f"Cannot verify migration for unknown build system: {step.recipe}"
        return
    result = ctx.runner.build_verifier(
        state.workspace.path,
        command,
        timeout=ctx.runner.timeout,
        output_limit=ctx.runner.output_limit,
        environment=ctx.environment(state.current_java),
    )
    contract = contract_for_step(state)
    result = verify_contract(
        contract,
        state.workspace.path,
        state.workspace.artifact_directory / "checks",
        result,
        environment=lambda java: ctx.environment(java or state.current_java),
        agent_applied=review_repair
        or state.model_applied
        or (state.pending and ctx.stages[state.stage_index].uses_model),
    )
    if state.retry_recipe and result.failure_kind != "integrity":
        assert state.execution is not None
        result = result.model_copy(
            update={
                "exit_code": 1,
                "failure_kind": "capability",
                "stderr": state.execution.stderr,
                "unresolved_gaps": sorted(
                    set(result.unresolved_gaps) | {gap.capability for gap in state.execution_gaps}
                ),
            }
        )
    if result.failure_kind == "integrity":
        state.failure_reason = "Migration verification integrity failure"
        state.failure_message = result.stderr
    state.outcome = "verification_passed" if result.green else "verification_failed"
    if state.pending:
        state.candidate = result
    else:
        state.build = result


def contract_for_step(state: MigrationExecutionState) -> MigrationContract | None:
    step = state.plan.steps[state.index - 1]
    contract = step.migration_contract
    if state.execution_gaps:
        checks = contract.checks if contract else []
        gaps = {gap.id: gap for gap in (contract.gaps if contract else [])}
        for gap in state.execution_gaps:
            gaps[gap.id] = gap.model_copy(
                update={
                    "required_checks": [
                        check.id
                        for check in checks
                        if check.required and gap.capability in check.capabilities
                    ]
                }
            )
        contract = MigrationContract(gaps=list(gaps.values()), checks=checks)
    return contract


def checkpoint_step(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    ctx.close_review_baseline()
    step = state.plan.steps[state.index - 1]
    assert state.execution is not None and state.execution.green
    checkpoint = None
    if ctx.worktrees is not None:
        assert state.execution is not None and state.build is not None
        assert verification_satisfies(contract_for_step(state), state.build)
        workspace = ctx.workspace(state)
        checkpoint = ctx.worktrees.checkpoint(
            workspace, state.index, step, state.execution, state.build, label(state)
        )
        state.current_revision = checkpoint
    result = StepResult(
        step_id=f"{state.index}-{step.execution_type.value}",
        status=RunStatus.COMPLETED,
        message=f"{step.execution_type.value} "
        + ("applied and build passed" if state.apply else "dry run completed")
        + f": {step.recipe}",
        execution=state.execution,
        verification=state.build,
        repairs=state.repairs,
        attempts=1 + len(state.repairs),
        workspace=state.workspace.path if state.workspace else None,
        checkpoint=checkpoint,
    )
    if ctx.store is not None:
        assert (
            state.workspace is not None
            and state.execution is not None
            and state.build is not None
            and checkpoint is not None
        )
        manifest = ctx.store.load_manifest()
        ctx.store.save_step(
            StepReceipt(
                run_id=state.run_id,
                plan_digest=manifest.plan_digest,
                step=state.index,
                recipe=step,
                base_revision=state.workspace.base_revision,
                checkpoint=checkpoint,
                generation=state.generation,
                java=state.current_java,
                execution=state.execution,
                verification=state.build,
                workspace=state.workspace.path,
                result=result,
            )
        )
    state.results.append(result)
    ctx.progress(f"Migration {state.index}/{len(state.plan.steps)} completed: {label(state)}")
    state.index += 1


def record_step_failure(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    step = state.plan.steps[state.index - 1]
    artifacts = None
    if state.failure_reason == "Post-migration build failed":
        ctx.progress(
            f"Migration {state.index}/{len(state.plan.steps)} failed verification: {label(state)}"
        )
    if ctx.worktrees is not None and state.workspace is not None:
        artifacts = ctx.worktrees.record_failure(
            ctx.workspace(state),
            state.index,
            step,
            state.failure_reason,
            state.execution,
            state.build,
        )
        if state.repairs:
            (artifacts / "repairs.json").write_text(
                json.dumps([item.model_dump(mode="json") for item in state.repairs], indent=2)
                + "\n"
            )
    state.results.append(
        StepResult(
            step_id=f"{state.index}-{step.execution_type.value}",
            status=RunStatus.FAILED,
            message=state.failure_message,
            execution=state.execution,
            verification=state.build,
            repairs=state.repairs,
            attempts=1 + len(state.repairs) if state.execution is not None else 0,
            workspace=state.workspace.path if state.workspace else None,
            failure_artifacts=artifacts,
        )
    )
    state.status = "failed"


def publish_result(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    if ctx.worktrees is None:
        return
    assert state.starting_revision is not None and state.current_revision is not None
    if (
        state.publish
        and state.baseline_verification is not None
        and state.baseline_verification.green
        and (state.current_revision != state.starting_revision or state.status == "completed")
    ):
        intent = PublicationIntent(
            starting_revision=state.starting_revision, target_revision=state.current_revision
        )
        assert ctx.store is not None
        ctx.store.save_publication(intent)
        ctx.progress("Applying the last verified checkpoint to the source checkout ...")
        current = ctx.worktrees._git(ctx.runner.store.repository, "rev-parse", "HEAD").strip()
        state.published_revision = (
            current
            if current == intent.target_revision
            else ctx.worktrees.publish(state.starting_revision, state.current_revision)
        )
        ctx.store.save_publication(intent.model_copy(update={"completed": True}))
        ctx.progress(f"Applied verified result: {state.published_revision[:12]}")
    ctx.worktrees.finish(state.status, state.current_revision, state.published_revision)


def finish_run(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> MigrationRun:
    result = MigrationRun(
        modernization_plan_id=state.plan.modernization_plan_id,
        modernization_plan_digest=state.plan.modernization_plan_digest,
        plan_id=state.plan.plan_id,
        status=RunStatus(state.status),
        run_id=state.run_id,
        starting_revision=state.starting_revision,
        final_revision=state.current_revision,
        published_revision=state.published_revision,
        verified_java=state.current_java if state.status == "completed" else None,
        baseline_verification=state.baseline_verification,
        baseline_artifacts=state.baseline_artifacts,
        steps=state.results,
    )
    if ctx.store is not None:
        ctx.store.save_result(result)
    return result
