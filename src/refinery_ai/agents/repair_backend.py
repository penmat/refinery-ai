"""Select a migration repair backend without changing orchestration policy."""

from __future__ import annotations

import os
from collections.abc import Callable

from refinery_ai.agents.ai_repair import AiRepairAgent
from refinery_ai.agents.cli_repair import CliRepairAgent
from refinery_ai.agents.coding_agents import (
    ClaudeRepairAgent,
    CodexRepairAgent,
    OpenCodeRepairAgent,
    opencode_model,
)
from refinery_ai.agents.pi_repair import PiRepairAgent
from refinery_ai.config import Settings
from refinery_ai.migrations.deterministic_repair import DeterministicMigrationRepairer
from refinery_ai.migrations.execution_state import MigrationPolicy
from refinery_ai.migrations.repair import MigrationRepairStage
from refinery_ai.models import CodingAgentPermissions, RepairBackend, RepairMode
from refinery_ai.repair_review import ReviewAfter

CODING_AGENTS: dict[RepairBackend, Callable[[Settings], CliRepairAgent]] = {
    RepairBackend.PI: PiRepairAgent,
    RepairBackend.OPENCODE: OpenCodeRepairAgent,
    RepairBackend.CODEX: CodexRepairAgent,
    RepairBackend.CLAUDE: ClaudeRepairAgent,
}


def _validate_coding_agent(backend: RepairBackend, provider: str | None, model: str | None) -> None:
    if backend in (RepairBackend.CODEX, RepairBackend.CLAUDE) and provider is not None:
        raise ValueError("Configure the provider in the selected agent; omit coding-agent-provider")
    if backend is RepairBackend.OPENCODE:
        opencode_model(provider, model)


def validate_configured_review(config: Settings | MigrationPolicy) -> None:
    if config.review_after is ReviewAfter.OFF:
        if config.review_repair_attempts:
            raise ValueError("Review repair attempts require --review-after")
        return

    backend = RepairBackend(config.repair_backend)
    if backend is RepairBackend.INTERNAL:
        if config.repair_mode == RepairMode.DISABLED:
            raise ValueError("Internal review requires an enabled --repair-mode")
        if config.repair_mode == RepairMode.LOCAL and not (
            config.repair_model and config.repair_model.startswith("ollama:")
        ):
            raise ValueError("Internal review in local mode requires an ollama: repair model")
        return

    if config.repair_mode == RepairMode.LOCAL:
        raise ValueError("External review repairs and review cannot run in strict local mode")
    if os.name != "posix":
        raise ValueError("External review requires POSIX process-group support")
    _validate_coding_agent(backend, config.coding_agent_provider, config.coding_agent_model)


def build_review_repair_agent(
    policy: MigrationPolicy, stages: tuple[MigrationRepairStage, ...]
) -> AiRepairAgent | CliRepairAgent | None:
    if not policy.review_repair_attempts:
        return None
    backend = RepairBackend(policy.repair_backend)
    if backend is RepairBackend.INTERNAL:
        return internal_review_agent(stages)
    return build_coding_agent(policy)


def internal_review_agent(stages: tuple[MigrationRepairStage, ...]) -> AiRepairAgent:
    for stage in stages:
        if isinstance(stage.repairer, AiRepairAgent):
            return stage.repairer
    raise ValueError("Review requires a configured internal repair agent")


def build_coding_agent(policy: MigrationPolicy, *, read_only: bool = False) -> CliRepairAgent:
    backend = RepairBackend(policy.repair_backend)
    _validate_coding_agent(backend, policy.coding_agent_provider, policy.coding_agent_model)
    return CODING_AGENTS[backend](
        Settings.model_construct(
            coding_agent_model=policy.coding_agent_model,
            coding_agent_provider=policy.coding_agent_provider,
            coding_agent_permissions=(
                CodingAgentPermissions.INHERIT if read_only else policy.coding_agent_permissions
            ),
            pi_executable=policy.pi_executable,
            opencode_executable=policy.opencode_executable,
            codex_executable=policy.codex_executable,
            claude_executable=policy.claude_executable,
            command_timeout_seconds=policy.timeout,
            max_output_characters=policy.output_limit,
        )
    )


def validate_repair_policy(settings: Settings) -> None:
    validate_configured_review(settings)
    if (
        settings.repair_backend is not RepairBackend.INTERNAL
        and settings.repair_mode is RepairMode.LOCAL
    ):
        raise ValueError(
            f"{settings.repair_backend.value} cannot enforce the strict local repair policy; "
            "use configured-provider with a local model configured in the agent, "
            "or select the internal backend"
        )
    if settings.repair_mode is RepairMode.DISABLED:
        return
    _validate_coding_agent(
        settings.repair_backend, settings.coding_agent_provider, settings.coding_agent_model
    )


def build_repair_stages(settings: Settings) -> tuple[MigrationRepairStage, ...]:
    """Keep deterministic repair first and instantiate only the selected model adapter."""
    validate_repair_policy(settings)
    stages = (
        MigrationRepairStage(
            "deterministic",
            DeterministicMigrationRepairer(),
            settings.max_deterministic_repair_attempts,
        ),
    )
    if settings.repair_mode is RepairMode.DISABLED:
        return stages
    if settings.repair_backend is not RepairBackend.INTERNAL:
        model_stage = MigrationRepairStage(
            settings.repair_backend.value,
            CODING_AGENTS[settings.repair_backend](settings),
            settings.max_repair_attempts,
            uses_model=True,
        )
    else:
        model_stage = MigrationRepairStage(
            "AI", AiRepairAgent(settings), settings.max_repair_attempts, uses_model=True
        )
    return (*stages, model_stage)


def migration_policy(settings: Settings) -> MigrationPolicy:
    stages = [("deterministic", settings.max_deterministic_repair_attempts, False)]
    if settings.repair_mode is not RepairMode.DISABLED:
        stages.append(
            (
                settings.repair_backend.value
                if settings.repair_backend is not RepairBackend.INTERNAL
                else "AI",
                settings.max_repair_attempts,
                True,
            )
        )
    return MigrationPolicy(
        repair_mode=settings.repair_mode.value,
        repair_backend=settings.repair_backend.value,
        review_after=settings.review_after,
        review_agent=settings.review_agent,
        review_timeout_seconds=settings.review_timeout_seconds,
        review_repair_attempts=settings.review_repair_attempts,
        repair_model=settings.repair_model
        if settings.repair_backend is RepairBackend.INTERNAL
        else None,
        coding_agent_model=settings.coding_agent_model,
        coding_agent_provider=settings.coding_agent_provider,
        pi_executable=settings.pi_executable,
        opencode_executable=settings.opencode_executable,
        codex_executable=settings.codex_executable,
        claude_executable=settings.claude_executable,
        coding_agent_permissions=settings.coding_agent_permissions,
        ollama_base_url=settings.ollama_base_url,
        max_repair_attempts=settings.max_repair_attempts,
        max_deterministic_repair_attempts=settings.max_deterministic_repair_attempts,
        stages=stages,
        timeout=settings.command_timeout_seconds,
        output_limit=settings.max_output_characters,
    )
