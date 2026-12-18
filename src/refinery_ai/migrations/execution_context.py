"""Invocation-only services; never stored in a graph checkpoint."""

from __future__ import annotations

from typing import TYPE_CHECKING

from refinery_ai.agents.repair_backend import (
    build_coding_agent,
    build_review_repair_agent,
    internal_review_agent,
    validate_configured_review,
)
from refinery_ai.agents.repair_snapshot import RepairSnapshot
from refinery_ai.migrations.events import MigrationReporter
from refinery_ai.migrations.execution_state import (
    MigrationExecutionState,
    MigrationPolicy,
    MigrationRequest,
)
from refinery_ai.migrations.repair import MigrationRepairStage, TransactionalMigrationRepairer
from refinery_ai.migrations.worktrees import GitWorktreeManager, StepWorkspace
from refinery_ai.models import RepairBackend
from refinery_ai.repair_review import ReviewAfter

if TYPE_CHECKING:
    from refinery_ai.migrations.run_store import MigrationRunStore
    from refinery_ai.migrations.runner import MigrationRunner


class MigrationExecutionContext:
    def __init__(
        self, runner: MigrationRunner, request: MigrationRequest, store: MigrationRunStore | None
    ) -> None:
        self.runner = runner
        self.request = request
        self.store = store
        self.profile_checkpoint = False
        self.worktrees: GitWorktreeManager | None = None
        self.reporter: MigrationReporter | None = None
        self.pending: TransactionalMigrationRepairer | None = None
        self.guard: RepairSnapshot | None = None
        self.review_baseline: RepairSnapshot | None = None
        self.stages: tuple[MigrationRepairStage, ...] = runner.repair_stages or ()
        if runner.repair_stages is None:
            self.stages = (
                (MigrationRepairStage("repair", runner.repairer, runner.max_repair_attempts),)
                if runner.repairer is not None
                else ()
            )

        policy = self.policy()
        backend = RepairBackend(policy.repair_backend)
        validate_configured_review(policy)
        self.reviewer = None
        if policy.review_after is not ReviewAfter.OFF:
            self.reviewer = (
                internal_review_agent(self.stages)
                if backend is RepairBackend.INTERNAL
                else build_coding_agent(policy, read_only=True)
            )
        self.review_repairer = build_review_repair_agent(policy, self.stages)

    def policy(self) -> MigrationPolicy:
        return self.runner.policy or MigrationPolicy(
            resumable=not bool(self.stages),
            stages=[(stage.name, stage.max_attempts, stage.uses_model) for stage in self.stages],
            timeout=self.runner.timeout,
            output_limit=self.runner.output_limit,
        )

    def progress(self, message: str) -> None:
        self.runner.progress(message)

    def environment(self, java: int | None) -> dict[str, str] | None:
        return self.runner._jdk_environment(java)

    def workspace(self, state: MigrationExecutionState) -> StepWorkspace:
        assert state.workspace is not None
        return StepWorkspace(**state.workspace.model_dump())

    def close_review_baseline(self) -> None:
        if self.review_baseline is not None:
            self.review_baseline.close()
            self.review_baseline = None

    def rollback_pending(self) -> None:
        if self.pending is not None:
            self.pending.rollback_last()
            self.pending = None
        if self.guard is not None:
            self.guard.restore()
            self.guard.close()
            self.guard = None
