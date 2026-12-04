"""Load explicitly supplied, independently owned migration verification checks."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field

from refinery_ai.migration_contracts import MigrationCheck, MigrationContract


class _ManifestCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    command: list[str]
    capabilities: list[str] = Field(default_factory=list)
    required: bool = True
    timeout: int = 120
    java: int | None = None
    inputs: dict[str, str] | list[str] = Field(default_factory=dict)


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    checks: list[_ManifestCheck]


def load_verification_manifest(path: Path, repository: Path) -> list[MigrationCheck]:
    """Resolve external inputs and freeze their hashes before any agent can run."""
    manifest_path = path.expanduser().resolve()
    try:
        manifest = _Manifest.model_validate(yaml.safe_load(manifest_path.read_text()))
    except (OSError, yaml.YAMLError) as error:
        raise ValueError(
            f"Unable to read verification manifest {manifest_path}: {error}"
        ) from error
    root = repository.expanduser().resolve()
    checks: list[MigrationCheck] = []
    for definition in manifest.checks:
        inputs: dict[str, str] = {}
        for name in definition.inputs:
            candidate = Path(name).expanduser()
            if not candidate.is_absolute():
                candidate = manifest_path.parent / candidate
            try:
                if (
                    any(part.is_symlink() for part in (candidate, *candidate.parents))
                    or candidate.resolve().is_relative_to(root)
                    or not candidate.is_file()
                ):
                    raise ValueError(f"Verification input must be an external regular file: {name}")
                digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
            except OSError as error:
                raise ValueError(f"Unable to read verification input {name}: {error}") from error
            if isinstance(definition.inputs, dict) and definition.inputs[name] != digest:
                raise ValueError(f"Verification input changed: {name}")
            inputs[str(candidate.resolve())] = digest
        command = [_input_argument(arg, manifest_path.parent, inputs) for arg in definition.command]
        checks.append(
            MigrationCheck.model_validate(
                definition.model_dump() | {"inputs": inputs, "command": command}
            )
        )
    # Validate duplicate IDs using the same contract rules as saved plans.
    return MigrationContract(checks=checks).checks


def bind_verification_checks(
    contract: MigrationContract | None, checks: list[MigrationCheck]
) -> MigrationContract | None:
    """Add explicit checks and bind mandatory checks to matching capability gaps."""
    if contract is None and not checks:
        return None
    existing = contract or MigrationContract()
    combined = {check.id: check for check in existing.checks}
    for check in checks:
        if check.id in combined and combined[check.id] != check:
            raise ValueError(f"Cannot replace existing migration check: {check.id}")
        combined[check.id] = check
    gaps = []
    for gap in existing.gaps:
        required = list(gap.required_checks)
        required.extend(
            check.id
            for check in combined.values()
            if check.required and gap.capability in check.capabilities and check.id not in required
        )
        gaps.append(gap.model_copy(update={"required_checks": required}))
    return MigrationContract(gaps=gaps, checks=list(combined.values()))


def _input_argument(argument: str, directory: Path, inputs: dict[str, str]) -> str:
    """Ensure argv references execute the same external files whose hashes were frozen."""
    if not argument or "{repository}" in argument or "{artifacts}" in argument:
        return argument
    if argument.startswith("-") and "=" in argument:
        option, value = argument.split("=", 1)
        return option + "=" + _input_argument(value, directory, inputs)
    candidate = Path(argument).expanduser()
    if candidate.is_absolute():
        resolved = str(candidate.resolve())
    else:
        resolved = str((directory / candidate).resolve())
    if resolved in inputs:
        return resolved
    if not candidate.is_absolute() and any(candidate.name == Path(name).name for name in inputs):
        raise ValueError(f"Verification input argument is ambiguous: {argument}")
    return argument
