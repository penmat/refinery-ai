"""Versioned values shared by migration execution, persistence and recovery."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from refinery_ai.migration_contracts import MigrationGap
from refinery_ai.models import (
    CodingAgentPermissions,
    MigrationRun,
    PersistedMigrationPlan,
    RecipeRecommendation,
    StepResult,
    VerificationResult,
)
from refinery_ai.repair_review import RepairKind, RepairReview, ReviewAfter, ReviewAgent


class MigrationPolicy(BaseModel):
    resumable: bool = True
    repair_mode: str = "disabled"
    repair_backend: str = "internal"
    review_after: ReviewAfter = ReviewAfter.OFF
    review_agent: ReviewAgent | None = None
    review_timeout_seconds: int = Field(default=120, gt=0)
    review_repair_attempts: int = Field(default=0, ge=0)
    repair_model: str | None = None
    coding_agent_model: str | None = None
    coding_agent_provider: str | None = None
    pi_executable: str = "pi"
    opencode_executable: str = "opencode"
    codex_executable: str = "codex"
    claude_executable: str = "claude"
    coding_agent_permissions: CodingAgentPermissions = CodingAgentPermissions.INHERIT
    ollama_base_url: str | None = None
    max_repair_attempts: int = 3
    max_deterministic_repair_attempts: int = 4
    stages: list[tuple[str, int, bool]] = Field(default_factory=list)
    timeout: int = 900
    output_limit: int = 20_000


class MigrationRequest(BaseModel):
    plan_id: str | None = None
    apply: bool = False
    publish: bool = True
    expected_profile: str | None = None
    trusted_baseline_revision: str | None = None
    trusted_baseline_java: int | None = None
    resume_run_id: str | None = None
    resume_bound_run: bool = False


class RunManifest(BaseModel):
    schema_version: Literal[1] = 1
    run_id: str
    repository: Path
    state_directory: Path
    plan: PersistedMigrationPlan
    starting_revision: str
    policy: MigrationPolicy
    publish: bool
    profile_checkpoint: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def plan_digest(self) -> str:
        return hashlib.sha256(
            json.dumps(self.plan.model_dump(mode="json"), sort_keys=True).encode()
        ).hexdigest()


class BaselineReceipt(BaseModel):
    schema_version: Literal[1] = 1
    revision: str
    java: int | None
    verification: VerificationResult
    artifacts: Path | None = None


class StepReceipt(BaseModel):
    schema_version: Literal[1] = 1
    run_id: str
    plan_digest: str
    step: int
    recipe: RecipeRecommendation
    base_revision: str
    checkpoint: str
    generation: int
    java: int | None
    status: Literal["completed"] = "completed"
    execution: VerificationResult
    verification: VerificationResult
    workspace: Path
    result: StepResult


class PublicationIntent(BaseModel):
    schema_version: Literal[1] = 1
    starting_revision: str
    target_revision: str
    completed: bool = False


class RecoveryPoint(BaseModel):
    results: list[StepResult] = Field(default_factory=list)
    baseline: BaselineReceipt | None = None
    next_step: int = 1
    revision: str
    java: int | None = None
    generation: int = 1
    result: MigrationRun | None = None


class WorkspaceState(BaseModel):
    path: Path
    artifact_directory: Path
    base_revision: str


class MigrationExecutionState(BaseModel):
    schema_version: Literal[1] = 1
    plan: PersistedMigrationPlan
    run_id: str
    apply: bool
    publish: bool
    generation: int = 0
    index: int = 1
    current_java: int | None = None
    starting_revision: str | None = None
    current_revision: str | None = None
    published_revision: str | None = None
    baseline_verification: VerificationResult | None = None
    baseline_artifacts: Path | None = None
    results: list[StepResult] = Field(default_factory=list)
    status: str = "completed"
    workspace: WorkspaceState | None = None
    execution: VerificationResult | None = None
    build: VerificationResult | None = None
    candidate: VerificationResult | None = None
    repairs: list[VerificationResult] = Field(default_factory=list)
    accepted_repairs: list[RepairKind] = Field(default_factory=list)
    repair_review: RepairReview | None = None
    review_repairs_used: int = 0
    seen_review_findings: set[str] = Field(default_factory=set)
    stage_index: int = 0
    attempt: int = 0
    pending: bool = False
    pending_execution: VerificationResult | None = None
    pending_retry_recipe: bool = False
    model_applied: bool = False
    retry_recipe: bool = False
    execution_gaps: list[MigrationGap] = Field(default_factory=list)
    outcome: str | None = None
    failure_reason: str = ""
    failure_message: str = ""
