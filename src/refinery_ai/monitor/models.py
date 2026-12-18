"""Versioned, safe monitor API models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from refinery_ai.assessment.models import Assessment, Category, Deduction
from refinery_ai.models import DiscoverySnapshot
from refinery_ai.repair_review import RepairReview
from refinery_ai.test_coverage import InitialTestCoverage


class TopologyNode(BaseModel):
    id: str
    label: str


class TopologyEdge(BaseModel):
    source: str
    target: str
    conditional: bool = False


class GraphTopology(BaseModel):
    schema_version: Literal[1] = 1
    kind: Literal["profile", "migration", "modernization"]
    version: str
    nodes: list[TopologyNode]
    edges: list[TopologyEdge]
    historical: bool = True


class PlannedMigration(BaseModel):
    recipe: str
    name: str


class AssessmentScore(BaseModel):
    assessment_id: str
    created_at: datetime
    profile_fingerprint: str
    completeness: float
    overall: float | None
    categories: dict[Category, float | None]
    deductions: list[Deduction]
    test_coverage: InitialTestCoverage | None = None

    @classmethod
    def from_assessment(cls, assessment: Assessment) -> "AssessmentScore":
        return cls(
            assessment_id=assessment.assessment_id,
            created_at=assessment.created_at,
            profile_fingerprint=assessment.profile.fingerprint,
            completeness=assessment.completeness,
            overall=assessment.score.overall,
            categories=assessment.score.categories,
            deductions=sorted(assessment.score.deductions, key=lambda item: -item.points)[:3],
        )


class AnalysisSummary(BaseModel):
    assessment_score: AssessmentScore | None = None
    java_version: str | None = None
    spring_boot_version: str | None = None
    build_system: str | None = None
    frameworks: list[str] = Field(default_factory=list)
    module_versions: dict[str, dict[str, str | None]] = Field(default_factory=dict)
    spring_boot_detected: bool = False

    @classmethod
    def from_snapshot(
        cls,
        snapshot: DiscoverySnapshot,
        *,
        assessment_score: AssessmentScore | None = None,
        module_versions: dict[str, dict[str, str | None]] | None = None,
    ) -> "AnalysisSummary":
        from refinery_ai.discovery_versions import observed_module_versions

        return cls(
            assessment_score=assessment_score,
            java_version=snapshot.java_version,
            spring_boot_version=snapshot.spring_boot_version,
            spring_boot_detected=bool(snapshot.spring_boot_version)
            or any(d.group == "org.springframework.boot" for d in snapshot.dependencies),
            build_system=snapshot.build_system.value,
            frameworks=snapshot.frameworks,
            module_versions=observed_module_versions(snapshot)
            if module_versions is None
            else module_versions,
        )


class MonitorEvent(BaseModel):
    schema_version: Literal[1] = 1
    run_id: str
    sequence: int = Field(ge=1)
    timestamp: str
    event_id: str
    execution_id: str
    phase: str
    lifecycle: Literal[
        "started", "completed", "failed", "cancelled", "interrupted", "usage", "progress"
    ]
    generation: int = 0
    progress_message: str | None = None
    outcome: str | None = None
    apply: bool | None = None
    analysis: AnalysisSummary | None = None
    initial_test_coverage: InitialTestCoverage | None = None
    failure_reason: str | None = None
    model: str | None = None
    estimated_cost_usd: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    duration_seconds: float | None = None
    child_run_id: str | None = None
    parent_run_id: str | None = None
    parent_execution_id: str | None = None
    profile: str | None = None
    plan_id: str | None = None
    step: int | None = None
    recipe: str | None = None
    migration_name: str | None = None
    total_steps: int | None = None
    migrations: list[PlannedMigration] | None = None
    repair_stage: str | None = None
    repair_attempt: int | None = None
    repair_review: RepairReview | None = None
    java: int | None = None
    checkpoint: str | None = None


class NodeExecutionEntry(BaseModel):
    id: str
    node: str = "migrate"
    run_id: str
    parent_execution_id: str | None = None
    generation: int
    step: int
    recipe: str
    label: str
    attempt: int
    status: Literal[
        "active",
        "applied",
        "verified",
        "failed",
        "skipped",
        "cancelled",
        "interrupted",
        "previewed",
        "completed",
    ] = "active"


class RunSummary(BaseModel):
    run_id: str
    kind: Literal["profile", "migration", "modernization"]
    profile: str | None = None
    parent_run_id: str | None = None
    parent_execution_id: str | None = None
    status: str = "unknown"
    initial_test_coverage: InitialTestCoverage | None = None
    first_seen: str | None = None
    last_seen: str | None = None
    event_count: int = 0
    verified_recipes: int = 0
    execution_history: list[NodeExecutionEntry] = Field(default_factory=list)
    recipe: str | None = None
    step_status: str | None = None
    failure_reason: str | None = None
    migration_name: str | None = None
    step: int | None = None
    total_steps: int | None = None
    estimated_cost_usd: float | None = None
    unpriced_usage: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    diagnostics: list[str] = Field(default_factory=list)


class RunSnapshot(BaseModel):
    run: RunSummary
    events: list[MonitorEvent]
    topology: GraphTopology
    cursor: int
    diagnostics: list[str] = Field(default_factory=list)
