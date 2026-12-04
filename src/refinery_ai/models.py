"""Typed contracts shared by every factory stage."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import (
    BaseModel,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from refinery_ai.context_graph.models import ContextGraphInfo
from refinery_ai.migration_contracts import CheckResult, MigrationContract


class BuildSystem(StrEnum):
    MAVEN = "maven"
    GRADLE = "gradle"
    UNKNOWN = "unknown"


class StepStrategy(StrEnum):
    OPENREWRITE = "openrewrite"
    AI = "ai"
    COMMAND = "command"
    MANUAL_REVIEW = "manual_review"


class RunStatus(StrEnum):
    PLANNED = "planned"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


class Dependency(BaseModel):
    group: str
    artifact: str
    version: str | None = None
    scope: str | None = None


class Module(BaseModel):
    name: str
    path: Path
    java_files: int = 0
    test_files: int = 0


class DiscoverySnapshot(BaseModel):
    repository: Path
    build_system: BuildSystem
    build_files: list[Path] = Field(default_factory=list)
    modules: list[Module] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    java_version: str | None = None
    spring_boot_version: str | None = None
    non_utf8_application_properties: list[Path] = Field(default_factory=list)
    deferred_datasource_initialization_properties: list[Path] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    git_branch: str | None = None
    dirty: bool = False
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModernizationGoal(BaseModel):
    description: str = Field(min_length=3)
    target_java: int | None = Field(default=None, ge=8)


class ModernizationStep(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str
    strategy: StepStrategy
    rationale: str
    depends_on: list[str] = Field(default_factory=list)
    affected_files: list[str] = Field(default_factory=list)
    recipe: str | None = None
    acceptance_checks: list[str] = Field(default_factory=list, min_length=1)
    risk: str = "low"

    @model_validator(mode="after")
    def recipe_matches_strategy(self) -> ModernizationStep:
        if self.recipe and self.strategy is not StepStrategy.OPENREWRITE:
            raise ValueError("Only OpenRewrite steps may specify a recipe")
        return self


class ModernizationPlan(BaseModel):
    goal: ModernizationGoal
    summary: str
    steps: list[ModernizationStep] = Field(min_length=1)


class RecipePriority(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ExecutionType(StrEnum):
    OPENREWRITE = "openrewrite"
    UTF8 = "utf8"
    SPRING_PROPERTIES = "spring-properties"
    MAVEN_PROPERTY = "maven-property"


class RepairBackend(StrEnum):
    INTERNAL = "internal"
    PI = "pi"
    OPENCODE = "opencode"
    CODEX = "codex"
    CLAUDE = "claude"


class CodingAgentPermissions(StrEnum):
    MANAGED = "managed"
    INHERIT = "inherit"


class RepairMode(StrEnum):
    DISABLED = "disabled"
    LOCAL = "local"
    CONFIGURED_PROVIDER = "configured-provider"


class RecipeRecommendation(BaseModel):
    """An evidence-backed recipe suggestion; it is not authorization to run it."""

    execution_type: ExecutionType = ExecutionType.OPENREWRITE
    recipe: str
    recipe_artifact: str | None = None
    migration_contract: MigrationContract | None = None
    documentation: dict[str, Any] | None = None
    recipe_lock: dict[str, Any] | None = None
    objective_id: str | None = None
    options: dict[str, str | int | bool] = Field(default_factory=dict)
    reason: str
    evidence: list[str] = Field(min_length=1)
    expected_benefit: str
    priority: RecipePriority
    depends_on: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)

    @model_serializer(mode="wrap")
    def legacy_serialization(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        result: dict[str, Any] = handler(self)
        if self.migration_contract is None:
            result.pop("migration_contract", None)
        if self.documentation is None:
            result.pop("documentation", None)
        if self.recipe_lock is None:
            result.pop("recipe_lock", None)
        if self.objective_id is None:
            result.pop("objective_id", None)
        if not self.options:
            result.pop("options", None)
        return result


class RecipePlan(BaseModel):
    """Non-executing output from the catalog-aware planner."""

    # The planner is bounded to ten suggestions; profile completion may append
    # one canonical recipe per structured target and a target-state finalizer afterward.
    recommendations: list[RecipeRecommendation] = Field(default_factory=list, max_length=13)


class ModernizationLink(BaseModel):
    modernization_plan_id: str | None = None
    modernization_plan_digest: str | None = None

    @model_serializer(mode="wrap")
    def legacy_serialization(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        result: dict[str, Any] = handler(self)
        for name in ("modernization_plan_id", "modernization_plan_digest"):
            if getattr(self, name) is None:
                result.pop(name, None)
        return result


class PersistedMigrationPlan(ModernizationLink):
    """Planner-to-migration-agent handoff stored in the target repository."""

    plan_id: str
    profile: str | None = None
    snapshot: DiscoverySnapshot
    steps: list[RecipeRecommendation] = Field(default_factory=list)


class PatchProposal(BaseModel):
    """A model-proposed unified diff; the factory decides whether to apply it."""

    summary: str
    unified_diff: str
    affected_files: list[str]
    confidence: float = Field(ge=0, le=1)


class RepairProposal(PatchProposal):
    diagnosis: str


class VerificationResult(BaseModel):
    contract_results: list[CheckResult] = Field(default_factory=list)
    unresolved_gaps: list[str] = Field(default_factory=list)
    failure_kind: str | None = None

    @model_serializer(mode="wrap")
    def legacy_serialization(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        result: dict[str, Any] = handler(self)
        for name in ("contract_results", "unresolved_gaps", "failure_kind"):
            if not getattr(self, name):
                result.pop(name, None)
        return result

    command: list[str]
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float

    @property
    def green(self) -> bool:
        return (
            self.exit_code == 0
            and not self.unresolved_gaps
            and all(result.green for result in self.contract_results if result.required)
        )


class StepResult(BaseModel):
    step_id: str
    status: RunStatus
    message: str
    execution: VerificationResult | None = None
    verification: VerificationResult | None = None
    repairs: list[VerificationResult] = Field(default_factory=list)
    attempts: int = 0
    workspace: Path | None = None
    checkpoint: str | None = None
    failure_artifacts: Path | None = None


class MigrationRun(ModernizationLink):
    """Results from dispatching the steps in one persisted migration plan."""

    plan_id: str
    status: RunStatus
    run_id: str | None = None
    starting_revision: str | None = None
    final_revision: str | None = None
    published_revision: str | None = None
    verified_java: int | None = None
    baseline_verification: VerificationResult | None = None
    baseline_artifacts: Path | None = None
    steps: list[StepResult] = Field(default_factory=list)


class RunReport(ModernizationLink):
    run_id: str
    profile: str | None = None
    status: RunStatus
    snapshot: DiscoverySnapshot
    context_graph: ContextGraphInfo
    plan: ModernizationPlan | RecipePlan
    steps: list[StepResult] = Field(default_factory=list)
