"""Review a verified repair before creating its checkpoint."""

import logging
import subprocess

from refinery_ai.agents.cli_review import ReviewAgentError, review_with_codex
from refinery_ai.agents.repair_snapshot import RepairSnapshot
from refinery_ai.migrations.execution_context import MigrationExecutionContext
from refinery_ai.migrations.execution_state import MigrationExecutionState
from refinery_ai.migrations.step_execution import contract_for_step, label
from refinery_ai.repair_review import RepairReview

MAX_DIFF_CHARACTERS = 24_000


def review(ctx: MigrationExecutionContext, state: MigrationExecutionState) -> None:
    policy = ctx.policy()
    assert policy.review_agent is not None
    assert state.workspace is not None and state.build is not None and state.build.green
    report = RepairReview(agent=policy.review_agent, repairs=state.accepted_repairs, findings=[])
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
            findings = review_with_codex(
                state.workspace.path,
                step,
                state.build,
                diff,
                policy.codex_executable,
                policy.review_timeout_seconds,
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
            ctx.close_review_baseline()
    state.repair_review = report
    state.outcome = (
        "review_unavailable"
        if report.unavailable_reason
        else "findings_reported"
        if report.findings
        else "no_findings"
    )
