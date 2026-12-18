"""Review a verified repair and optionally attempt a verified follow-up."""

import logging
import posixpath
import re
import subprocess

from refinery_ai.agents.ai_repair import AiRepairAgent
from refinery_ai.agents.cli_review import (
    ReviewAgentError,
    review_prompt,
    review_with_cli,
    review_with_codex,
)
from refinery_ai.agents.repair_snapshot import RepairSnapshot
from refinery_ai.migrations.contract_verification import verification_satisfies
from refinery_ai.migrations.execution_context import MigrationExecutionContext
from refinery_ai.migrations.execution_state import MigrationExecutionState
from refinery_ai.migrations.step_execution import contract_for_step, label, verify_candidate
from refinery_ai.migrations.test_preservation import capture_test_contract, changed_test_contract
from refinery_ai.models import RepairBackend
from refinery_ai.repair_review import RepairReview, ReviewFindings

MAX_DIFF_CHARACTERS = 24_000


def review(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    policy = ctx.policy()
    reviewer = ctx.reviewer
    assert reviewer is not None
    backend = RepairBackend(policy.repair_backend)
    assert state.workspace is not None and state.build is not None and state.build.green
    report = RepairReview(agent=backend, repairs=state.accepted_repairs, findings=[])
    ctx.progress(f"Reviewing verified repair: {label(state)}")
    verified = None
    try:
        if ctx.review_baseline is None:
            report.unavailable_reason = "The pre-repair source snapshot is unavailable."
        else:
            step = state.plan.steps[state.index - 1]
            if contract := contract_for_step(state):
                step = step.model_copy(update={"migration_contract": contract})
            diff = ctx.review_baseline.source_diff(MAX_DIFF_CHARACTERS)
            verified = RepairSnapshot.capture(state.workspace.path)
            previous = state.repair_review.findings if state.repair_review else None
            if backend is RepairBackend.CODEX:
                findings = review_with_codex(
                    state.workspace.path,
                    step,
                    state.build,
                    diff,
                    policy.codex_executable,
                    policy.review_timeout_seconds,
                    model=policy.coding_agent_model,
                    previous_findings=previous,
                )
            else:
                prompt = review_prompt(state.workspace.path, step, state.build, diff, previous)
                if isinstance(reviewer, AiRepairAgent):
                    try:
                        findings = reviewer.review(prompt, policy.review_timeout_seconds)
                    except TimeoutError as error:
                        raise ReviewAgentError(
                            "The review agent timed out after "
                            f"{policy.review_timeout_seconds} seconds."
                        ) from error
                    except Exception as error:
                        raise ReviewAgentError(
                            "The internal review model did not return a report."
                        ) from error
                else:
                    findings = review_with_cli(
                        backend, reviewer, prompt, policy.review_timeout_seconds
                    )
            report.findings = findings.findings
    except ReviewAgentError as error:
        report.unavailable_reason = str(error)
    except (OSError, ValueError, subprocess.SubprocessError):
        logging.getLogger(__name__).warning("Could not run repair review", exc_info=True)
        report.unavailable_reason = "The review agent or its input was unavailable."
    finally:
        try:
            if verified is not None:
                try:
                    changed = verified.changed() or verified.git_state_changed()
                except (OSError, ValueError, subprocess.SubprocessError):
                    changed = True
                if changed:
                    verified.restore()
                    report.findings = []
                    report.unavailable_reason = (
                        "The review agent modified the workspace. Changes were restored."
                    )
        finally:
            if verified is not None:
                verified.close()
    state.repair_review = report
    state.outcome = (
        "review_unavailable"
        if report.unavailable_reason
        else "findings_reported"
        if report.findings
        else "no_findings"
    )

    if ctx.review_repairer is None or not report.findings:
        return
    keys = {
        f"{posixpath.normpath(finding.path)}:"
        f"{re.sub(r'\W+', ' ', finding.message.casefold()).strip()}"
        for finding in report.findings
    }
    if keys & state.seen_review_findings:
        state.outcome = "review_findings_repeated"
    elif state.review_repairs_used >= policy.review_repair_attempts:
        state.outcome = "review_attempt_limit_reached"
    state.seen_review_findings.update(keys)


def repair_review_findings(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    assert ctx.review_repairer is not None and state.repair_review is not None
    assert state.workspace is not None and state.build is not None and state.build.green
    state.review_repairs_used += 1
    attempt_limit = ctx.policy().review_repair_attempts
    ctx.progress(
        f"Repairing review findings {state.review_repairs_used}/{attempt_limit}: {label(state)}"
    )
    repository = state.workspace.path
    step = state.plan.steps[state.index - 1]
    contract = contract_for_step(state)
    if contract is not None:
        step = step.model_copy(update={"migration_contract": contract})
    state.outcome = "review_repair_rejected"
    try:
        original_tests = capture_test_contract(repository)
        ctx.guard = RepairSnapshot.capture(repository)
        ctx.pending = ctx.review_repairer
        result = ctx.review_repairer.repair_review_findings(
            repository, step, ReviewFindings(findings=state.repair_review.findings)
        )
        if problem := changed_test_contract(repository, original_tests):
            result = result.model_copy(update={"exit_code": 1, "stderr": problem})
        elif ctx.guard.git_state_changed():
            result = result.model_copy(
                update={"exit_code": 1, "stderr": "Repair changed Git state"}
            )
        result = result.model_copy(update={"command": ["refinery", "review-repair"]})
        state.repairs.append(result)
        if not result.green:
            return
        candidate = state.model_copy(deep=True)
        assert candidate.workspace is not None
        candidate.workspace.artifact_directory /= f"review-repair-{state.review_repairs_used}"
        candidate.build = None
        state.outcome = "review_repair_rolled_back"
        verify_candidate(ctx, candidate, review_repair=True)
        if (
            candidate.failure_reason
            or candidate.build is None
            or not verification_satisfies(contract, candidate.build)
        ):
            return
        problem = changed_test_contract(repository, original_tests)
        if problem or ctx.guard.git_state_changed():
            ctx.progress(problem or "Review repair verification changed Git state")
            return
        ctx.pending.accept_last()
        ctx.pending = None
        ctx.guard.close()
        ctx.guard = None
        state.build = candidate.build
        state.model_applied = True
        if "ai" not in state.accepted_repairs:
            state.accepted_repairs.append("ai")
        state.outcome = "review_repair_verified"
    except (OSError, ValueError, subprocess.SubprocessError):
        logging.getLogger(__name__).warning("Review repair failed", exc_info=True)
    finally:
        if state.outcome != "review_repair_verified":
            ctx.rollback_pending()
            ctx.progress(f"Kept the previous verified repair: {label(state)}")
