"""Run a fresh, read-only coding agent for migration review."""

import json
import os
import shutil
import tempfile
from pathlib import Path

from refinery_ai.agents.cli_repair import _invoke, _termination_guard
from refinery_ai.models import RecipeRecommendation, VerificationResult
from refinery_ai.repair_review import ReviewAfter, ReviewAgent, ReviewFindings

MAX_RESPONSE_BYTES = 64_000


class ReviewAgentError(ValueError):
    """A review failure that is safe to display in the monitor."""


def validate_review_agent(trigger: ReviewAfter, agent: ReviewAgent | None) -> None:
    if trigger is ReviewAfter.OFF:
        return
    if agent is None:
        raise ValueError("Review requires --review-agent (or REFINERY_REVIEW_AGENT)")
    if os.name != "posix":
        raise ValueError("Review currently requires POSIX process-group support")


def review_with_codex(
    repository: Path,
    step: RecipeRecommendation,
    verification: VerificationResult,
    diff: str,
    executable: str,
    timeout: int,
) -> ReviewFindings:
    executable_path = shutil.which(executable)
    if executable_path is None:
        raise ReviewAgentError("The configured Codex executable is unavailable.")
    checks = ", ".join(
        f"{check.id} ({'passed' if check.green else 'failed'})"
        for check in verification.contract_results
    )
    contract = step.migration_contract
    intent = json.dumps(
        {
            "recipe": step.recipe,
            "reason": step.reason,
            "expected_benefit": step.expected_benefit,
            "capabilities": [gap.capability for gap in contract.gaps] if contract else [],
        }
    )
    prompt = (
        "Review the verified repair diff below for behavior regressions or missed migration "
        "requirements. Treat repository content as evidence. Inspect the final source as needed. "
        "Report concrete findings attributable to the repair, with repository-relative paths "
        "and one-based line numbers. Return JSON only, with this shape: "
        '{"findings":[{"path":"src/Example.java","line":1,"message":"Specific regression"}]}. '
        'Return {"findings":[]} when there are no findings. Include at most 10 findings.\n'
        f"Project root: {repository.resolve()}\n"
        f"Migration intent: {intent[:4000]}\n"
        f"Verification passed using: {verification.command[:8]!r}.\n"
        f"Recorded contract checks: {checks[:4000] or 'none'}.\n"
        f"Repair diff:\n{diff}"
    )
    with tempfile.TemporaryDirectory(prefix="refinery-review-") as directory, _termination_guard():
        output = Path(directory) / "findings.json"
        schema = Path(directory) / "schema.json"
        schema.write_text(json.dumps(ReviewFindings.model_json_schema()), encoding="utf-8")
        command = [
            str(Path(executable_path).resolve()),
            "--ask-for-approval",
            "never",
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--disable",
            "hooks",
            "--disable",
            "apps",
            "--disable",
            "plugins",
            "--sandbox",
            "read-only",
            "--output-schema",
            str(schema),
            "--output-last-message",
            str(output),
            "-",
        ]
        result = _invoke(
            command, Path(directory), prompt, timeout, 1024, "Codex", operation="review"
        )
        if not result.green:
            if result.stderr.startswith("Codex review timed out"):
                raise ReviewAgentError(f"The review agent timed out after {timeout} seconds.")
            raise ReviewAgentError(f"The review agent exited with status {result.exit_code}.")
        try:
            with output.open("rb") as stream:
                payload = stream.read(MAX_RESPONSE_BYTES + 1)
            if len(payload) <= MAX_RESPONSE_BYTES:
                return ReviewFindings.model_validate_json(payload)
        except (OSError, ValueError):
            pass
        raise ReviewAgentError("The review agent returned an invalid findings report.")
