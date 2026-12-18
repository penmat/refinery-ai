"""Configuration and persisted results for advisory repair review."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from refinery_ai.models import RepairBackend

RepairKind = Literal["deterministic", "ai"]


class ReviewAfter(StrEnum):
    OFF = "off"
    AI = "ai"
    DETERMINISTIC = "deterministic"
    BOTH = "both"

    def matches(self, repairs: list[RepairKind]) -> bool:
        return bool(repairs) and (self is ReviewAfter.BOTH or self.value in repairs)


ReviewAgent = RepairBackend


class ReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    line: int = Field(ge=1)
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


class ReviewFindings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[ReviewFinding] = Field(max_length=10)


class RepairReview(ReviewFindings):
    agent: ReviewAgent
    repairs: list[RepairKind]
    unavailable_reason: str | None = None
