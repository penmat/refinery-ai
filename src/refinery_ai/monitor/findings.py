"""Durable findings reports, kept outside bounded monitor event records."""

from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from refinery_ai.migrations.run_store import atomic_json, safe_owned_path

if TYPE_CHECKING:
    from refinery_ai.modernization.runner import ModernizationRunResult

MAX_REPORT_BYTES = 16 * 1024 * 1024


class RunFindingsReport(BaseModel):
    run_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    generation: int = Field(ge=0)
    message: str
    findings: list[dict[str, str]]
    limitations: list[str]
    objectives: list[dict[str, str]]


def save_run_findings(
    state_root: Path, run_id: str, generation: int, result: "ModernizationRunResult"
) -> None:
    report = RunFindingsReport(
        run_id=run_id,
        generation=generation,
        message=result.message,
        findings=result.findings,
        limitations=result.limitations,
        objectives=result.objectives,
    )
    relative = f"monitor-findings/{report.run_id}-{report.generation}.json"
    path = safe_owned_path(state_root, relative)
    safe_owned_path(state_root, relative + ".tmp")
    atomic_json(path, report)
