"""Reusable capability gaps and independent migration verification obligations."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ContractValue(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MigrationGap(ContractValue):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    capability: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    reason: str = Field(min_length=1)
    files: list[str] = Field(default_factory=list)
    required_checks: list[str] = Field(default_factory=list)

    @field_validator("files")
    @classmethod
    def repository_paths(cls, values: list[str]) -> list[str]:
        for value in values:
            path = PurePosixPath(value)
            if not value or path.is_absolute() or ".." in path.parts or "\\" in value:
                raise ValueError("Capability evidence must use safe repository-relative paths")
        return values


class MigrationCheck(ContractValue):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    command: list[str] = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    required: bool = True
    timeout: int = Field(default=120, ge=1, le=3600)
    java: int | None = Field(default=None, ge=8)
    inputs: dict[str, str] = Field(default_factory=dict)

    @field_validator("command")
    @classmethod
    def executable_argv(cls, value: list[str]) -> list[str]:
        if not value[0].strip() or any("\0" in arg for arg in value):
            raise ValueError("A check requires a nonempty executable and valid argv")
        return value

    @field_validator("inputs")
    @classmethod
    def pinned_inputs(cls, value: dict[str, str]) -> dict[str, str]:
        import re

        for name, digest in value.items():
            if (
                not PurePosixPath(name).is_absolute()
                or ".." in PurePosixPath(name).parts
                or not re.fullmatch(r"[a-f0-9]{64}", digest)
            ):
                raise ValueError("Independent inputs require absolute paths and SHA256 digests")
        return value


class MigrationContract(ContractValue):
    schema_version: Literal[1] = 1
    gaps: list[MigrationGap] = Field(default_factory=list)
    checks: list[MigrationCheck] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_obligations(self) -> Self:
        checks = {check.id: check for check in self.checks}
        if len(checks) != len(self.checks) or len({gap.id for gap in self.gaps}) != len(self.gaps):
            raise ValueError("Duplicate migration check or gap ID")
        for gap in self.gaps:
            for check_id in gap.required_checks:
                if check_id not in checks or not checks[check_id].required:
                    raise ValueError("Gap obligations must reference existing required checks")
                if gap.capability not in checks[check_id].capabilities:
                    raise ValueError("Required check does not cover the gap capability")
        return self

    def verified_by(self, outcomes: list[CheckResult]) -> bool:
        by_id = {outcome.id: outcome for outcome in outcomes}
        return (
            len(by_id) == len(outcomes)
            and set(by_id) == {check.id for check in self.checks}
            and all(by_id[check.id].green for check in self.checks if check.required)
            and all(
                gap.required_checks and all(by_id[name].green for name in gap.required_checks)
                for gap in self.gaps
            )
        )


class CheckResult(ContractValue):
    id: str
    required: bool = True
    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0
    artifact_directory: str | None = None

    @property
    def green(self) -> bool:
        return self.exit_code == 0


class MigrationCapabilityError(ValueError):
    """Unsupported semantics eligible for repair, never a provenance/path failure."""

    def __init__(self, capability: str, reason: str, files: tuple[str, ...] = ()) -> None:
        super().__init__(reason)
        self.capability = capability
        self.reason = reason
        self.files = files

    def to_gap(self) -> MigrationGap:
        return MigrationGap(
            id=self.capability,
            capability=self.capability,
            reason=self.reason,
            files=list(self.files),
        )
