"""Run a fresh, read-only coding agent for migration review."""

import json
import re
import shutil
import tempfile
from pathlib import Path

from refinery_ai.agents.cli_repair import CliRepairAgent, _invoke, _termination_guard
from refinery_ai.models import RecipeRecommendation, RepairBackend, VerificationResult
from refinery_ai.repair_review import ReviewFinding, ReviewFindings

MAX_RESPONSE_BYTES = 64_000


class ReviewAgentError(ValueError):
    """A review failure that is safe to display in the monitor."""


def review_prompt(
    repository: Path,
    step: RecipeRecommendation,
    verification: VerificationResult,
    diff: str,
    previous_findings: list[ReviewFinding] | None,
) -> str:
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
    if previous_findings:
        previous = ReviewFindings(findings=previous_findings).model_dump_json()
        prompt += (
            "\nPreviously reported findings: "
            + previous
            + "\nFor any issue that persists, reuse its exact previous message and update its line."
        )
    return prompt


def review_with_codex(
    repository: Path,
    step: RecipeRecommendation,
    verification: VerificationResult,
    diff: str,
    executable: str,
    timeout: int,
    *,
    model: str | None = None,
    previous_findings: list[ReviewFinding] | None = None,
) -> ReviewFindings:
    executable_path = shutil.which(executable)
    if executable_path is None:
        raise ReviewAgentError("The configured Codex executable is unavailable.")
    prompt = review_prompt(repository, step, verification, diff, previous_findings)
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
        ]
        if model is not None:
            command.extend(["--model", model])
        command.append("-")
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


def review_with_cli(
    backend: RepairBackend, reviewer: CliRepairAgent, prompt: str, timeout: int
) -> ReviewFindings:
    """Run a prompt-only reviewer using the configured agent and model."""
    command = reviewer.command()
    if backend is RepairBackend.PI:
        command.extend(
            [
                "--no-tools",
                "--no-extensions",
                "--no-skills",
                "--no-prompt-templates",
                "--no-context-files",
            ]
        )
    elif backend is RepairBackend.CLAUDE:
        command.extend(["--safe-mode", "--restricted", "--tools", "", "--strict-mcp-config"])
    elif backend is RepairBackend.OPENCODE:
        command.insert(1, "--pure")
        command.extend(["--agent", "refinery-review"])
    else:
        raise ValueError(f"Unexpected prompt-only review backend: {backend.value}")
    executable = shutil.which(command[0])
    if executable is None:
        raise ReviewAgentError(f"The configured {backend.value} executable is unavailable.")
    command = [str(Path(executable).resolve()), *command[1:]]
    environment = None
    if backend is RepairBackend.OPENCODE:
        permission = {"*": "deny"}
        environment = {
            "OPENCODE_PURE": "1",
            "OPENCODE_PERMISSION": json.dumps(permission),
            "OPENCODE_CONFIG_CONTENT": json.dumps(
                {
                    "permission": permission,
                    "share": "disabled",
                    "agent": {"refinery-review": {"mode": "primary", "permission": permission}},
                }
            ),
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
        }
    with tempfile.TemporaryDirectory(prefix="refinery-review-") as directory, _termination_guard():
        result = _invoke(
            command,
            Path(directory),
            prompt,
            timeout,
            MAX_RESPONSE_BYTES,
            backend.value,
            operation="review",
            extra_env=environment,
        )
    if not result.green:
        if result.stderr.startswith(f"{backend.value} review timed out"):
            raise ReviewAgentError(f"The review agent timed out after {timeout} seconds.")
        raise ReviewAgentError(f"The review agent exited with status {result.exit_code}.")
    payload = result.stdout.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", payload, flags=re.DOTALL)
    try:
        return ReviewFindings.model_validate_json(fenced.group(1) if fenced else payload)
    except ValueError as error:
        raise ReviewAgentError("The review agent returned an invalid findings report.") from error
