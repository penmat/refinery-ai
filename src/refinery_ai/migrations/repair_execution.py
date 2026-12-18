"""One-attempt repair operations; routing and budgets are explicit graph state."""

from refinery_ai.agents.repair_snapshot import RepairSnapshot
from refinery_ai.migrations.deterministic_repair import springdoc_repair_applicable
from refinery_ai.migrations.execution_context import MigrationExecutionContext
from refinery_ai.migrations.execution_state import MigrationExecutionState
from refinery_ai.migrations.repair import TransactionalMigrationRepairer
from refinery_ai.migrations.step_execution import contract_for_step, label
from refinery_ai.migrations.test_preservation import capture_test_contract, changed_test_contract
from refinery_ai.repair_review import RepairKind, ReviewAfter
from refinery_ai.telemetry import observe_llm


def select_repair(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    assert state.build is not None and state.workspace is not None
    if state.build.failure_kind == "integrity":
        state.failure_reason = "Migration verification integrity failure"
        state.failure_message = state.build.stderr
        return
    contract = contract_for_step(state)
    missing = (
        [gap.capability for gap in contract.gaps if not gap.required_checks] if contract else []
    )
    if missing:
        state.failure_reason = "Independent verification is required"
        state.failure_message = (
            "Independent verification is required for migration capabilities: "
            + ", ".join(sorted(set(missing)))
            + ". Add suitable checks and replan; a repair cannot supply its own proof."
        )
        return
    while state.stage_index < len(ctx.stages):
        stage = ctx.stages[state.stage_index]
        if state.attempt >= stage.max_attempts or (
            not stage.uses_model
            and (
                state.build.unresolved_gaps
                or not springdoc_repair_applicable(state.workspace.path, state.build)
            )
        ):
            state.stage_index += 1
            state.attempt = 0
        else:
            state.attempt += 1
            return
    state.failure_reason = (
        "Post-migration verification failed"
        if state.build.contract_results or state.build.unresolved_gaps
        else "Post-migration build failed"
    )
    state.failure_message = (
        f"{state.failure_reason}: {state.plan.steps[state.index - 1].recipe}"
        + (
            "; unverified capabilities: " + ", ".join(state.build.unresolved_gaps)
            if state.build.unresolved_gaps
            else ""
        )
    )


def repair(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    stage = ctx.stages[state.stage_index]
    assert state.workspace is not None and state.build is not None
    ctx.progress(
        f"Attempting {stage.name} repair {state.attempt}/{stage.max_attempts}: {label(state)}"
    )
    step = state.plan.steps[state.index - 1]
    contract = contract_for_step(state)
    if contract is not None:
        step = step.model_copy(update={"migration_contract": contract})
    state.pending_execution = state.execution
    state.pending_retry_recipe = state.retry_recipe
    original_tests = capture_test_contract(state.workspace.path)
    ctx.guard = RepairSnapshot.capture(
        state.workspace.path,
        for_review=ctx.policy().review_after is not ReviewAfter.OFF and not state.accepted_repairs,
    )
    if stage.uses_model:
        with observe_llm(
            "repair", run_id=state.run_id, plan_id=state.plan.plan_id, repair_attempt=state.attempt
        ):
            result = stage.repairer.repair(state.workspace.path, step, state.build)
    else:
        result = stage.repairer.repair(state.workspace.path, step, state.build)
    if isinstance(stage.repairer, TransactionalMigrationRepairer):
        ctx.pending = stage.repairer
    problem = changed_test_contract(state.workspace.path, original_tests)
    if problem or ctx.guard.git_state_changed():
        result = result.model_copy(
            update={"exit_code": 1, "stderr": problem or "Repair changed Git state"}
        )
    result = result.model_copy(update={"command": ["refinery", f"{stage.name.lower()}-repair"]})
    state.repairs.append(result)
    state.outcome = "applied" if result.green else "rejected"
    if not result.green:
        ctx.rollback_pending()
        ctx.progress(
            f"{stage.name.capitalize()} repair attempt {state.attempt} did not apply: "
            + (result.stderr.strip() or "no diagnostic was returned")
        )
        if not stage.uses_model:
            state.stage_index += 1
            state.attempt = 0
        return
    state.pending = True


def evaluate_repair(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    from refinery_ai.migrations.runner import _failure_score

    assert state.candidate is not None and state.build is not None
    stage = ctx.stages[state.stage_index]
    passed = {r.id for r in state.build.contract_results if r.required and r.green}
    current = {r.id for r in state.candidate.contract_results if r.required and r.green}
    acceptable = (
        state.candidate.failure_kind != "integrity"
        and passed <= current
        and (state.candidate.green or _failure_score(state.candidate) < _failure_score(state.build))
    )
    if acceptable:
        state.outcome = "accepted"
        if ctx.pending is not None:
            ctx.pending.accept_last()
            ctx.pending = None
        review_enabled = ctx.policy().review_after is not ReviewAfter.OFF
        if ctx.guard is not None:
            if review_enabled and not state.accepted_repairs:
                ctx.review_baseline = ctx.guard
            else:
                ctx.guard.close()
            ctx.guard = None
        if review_enabled:
            kind: RepairKind = "ai" if stage.uses_model else "deterministic"
            if kind not in state.accepted_repairs:
                state.accepted_repairs.append(kind)
        state.build = state.candidate
        state.model_applied = state.model_applied or stage.uses_model
    else:
        state.outcome = "rolled_back"
        ctx.rollback_pending()
        state.execution = state.pending_execution
        state.retry_recipe = state.pending_retry_recipe
        ctx.progress(
            f"Rolled back {stage.name} repair {state.attempt}: verification did not improve"
        )
    state.pending = False
    state.candidate = None
    state.pending_execution = None
