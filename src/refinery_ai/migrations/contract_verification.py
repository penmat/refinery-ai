"""Execute independent checks without treating a green build as behavioral proof."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from refinery_ai.agents.repair_snapshot import _entries
from refinery_ai.migration_contracts import CheckResult, MigrationContract
from refinery_ai.models import VerificationResult
from refinery_ai.verification import verify


def validate_check_inputs(contract: MigrationContract, repository: Path) -> None:
    root = repository.resolve()
    for check in contract.checks:
        for name, expected in check.inputs.items():
            path = Path(name)
            if (
                any(part.is_symlink() for part in (path, *path.parents))
                or path.resolve().is_relative_to(root)
                or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != expected
            ):
                raise ValueError(
                    f"Independent verification input changed or is not external: {name}"
                )


def verify_contract(
    contract: MigrationContract | None,
    repository: Path,
    artifacts: Path,
    build: VerificationResult,
    *,
    verifier: Callable[..., VerificationResult] = verify,
    environment: Callable[[int | None], dict[str, str] | None] | None = None,
    agent_applied: bool = False,
) -> VerificationResult:
    del agent_applied  # Independent proof, not model participation, discharges obligations.
    if contract is None:
        return build
    try:
        validate_check_inputs(contract, repository)
    except (OSError, ValueError) as error:
        return build.model_copy(
            update={"exit_code": 1, "failure_kind": "integrity", "stderr": str(error)}
        )
    outcomes: list[CheckResult] = []
    if build.green:
        artifacts.mkdir(parents=True, exist_ok=True)
        for check in contract.checks:
            output = artifacts / f"{check.id}-{uuid4().hex}"
            before = _entries(repository)
            command = [
                arg.replace("{repository}", str(repository.resolve())).replace(
                    "{artifacts}", str(output.resolve())
                )
                for arg in check.command
            ]
            try:
                result = verifier(
                    repository,
                    command,
                    timeout=check.timeout,
                    environment=environment(check.java) if environment else None,
                )
                validate_check_inputs(contract, repository)
                if _entries(repository) != before:
                    raise ValueError("Independent verification changed candidate source")
            except (OSError, ValueError) as error:
                return build.model_copy(
                    update={"exit_code": 1, "failure_kind": "integrity", "stderr": str(error)}
                )
            outcomes.append(
                CheckResult(
                    id=check.id,
                    required=check.required,
                    exit_code=result.exit_code,
                    stdout=result.stdout,
                    stderr=result.stderr,
                    duration_seconds=result.duration_seconds,
                    artifact_directory=str(output),
                )
            )
    passed = {result.id for result in outcomes if result.green}
    gaps = [
        gap.id
        for gap in contract.gaps
        if not gap.required_checks or not set(gap.required_checks) <= passed
    ]
    failed = [result for result in outcomes if result.required and not result.green]
    green = build.green and not gaps and not failed
    messages = [build.stderr] if build.stderr else []
    for gap in contract.gaps:
        if gap.id in gaps:
            messages.append(
                f"Unverified migration capability {gap.id} ({gap.capability}): {gap.reason}. "
                + (
                    "No independent verification obligation is configured."
                    if not gap.required_checks
                    else "Requires passing independent checks: " + ", ".join(gap.required_checks)
                )
            )
    for outcome in failed:
        messages.append(
            f"Independent check {outcome.id} failed:\n{outcome.stdout}\n{outcome.stderr}"
        )
    return build.model_copy(
        update={
            "exit_code": 0 if green else build.exit_code or 1,
            "contract_results": outcomes,
            "unresolved_gaps": gaps,
            "failure_kind": None if green else "capability" if gaps else "verification",
            "stderr": "\n".join(messages),
            "duration_seconds": build.duration_seconds + sum(r.duration_seconds for r in outcomes),
        }
    )


def verification_satisfies(contract: MigrationContract | None, result: VerificationResult) -> bool:
    return result.green and (contract is None or contract.verified_by(result.contract_results))
