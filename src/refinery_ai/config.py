"""Application configuration."""

from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from refinery_ai.models import CodingAgentPermissions, RepairBackend, RepairMode
from refinery_ai.repair_review import ReviewAfter, ReviewAgent


class Settings(BaseSettings):
    """Runtime policy and provider configuration."""

    model_config = SettingsConfigDict(env_prefix="REFINERY_", env_file=".env", extra="ignore")

    planner_model: str = "openai:gpt-5.6-luna"
    repair_model: str = "openai:gpt-5.6-luna"
    repair_backend: RepairBackend = RepairBackend.INTERNAL
    review_after: ReviewAfter = ReviewAfter.OFF
    review_agent: ReviewAgent | None = None
    review_timeout_seconds: int = Field(default=120, gt=0)
    review_repair_attempts: int = Field(default=0, ge=0)
    pi_executable: str = "pi"
    opencode_executable: str = "opencode"
    codex_executable: str = "codex"
    claude_executable: str = "claude"
    coding_agent_permissions: CodingAgentPermissions = CodingAgentPermissions.MANAGED
    coding_agent_model: str | None = None
    coding_agent_provider: str | None = None

    @field_validator(
        "pi_executable",
        "opencode_executable",
        "codex_executable",
        "claude_executable",
        "coding_agent_model",
        "coding_agent_provider",
    )
    @classmethod
    def nonblank_agent_setting(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Coding agent settings must not be blank")
        return value

    ollama_base_url: str | None = None
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    langsmith_api_key: SecretStr | None = Field(default=None, validation_alias="LANGSMITH_API_KEY")
    langsmith_tracing: bool = Field(default=False, validation_alias="LANGSMITH_TRACING")
    langsmith_project: str | None = Field(default=None, validation_alias="LANGSMITH_PROJECT")
    langsmith_endpoint: str | None = Field(default=None, validation_alias="LANGSMITH_ENDPOINT")
    otel_enabled: bool = False
    otel_service_name: str = "refinery-ai"
    otel_endpoint: str = "http://localhost:4318"
    otel_headers: SecretStr | None = None
    otel_include_content: bool = False
    state_directory: Path = Path(".refinery")
    migration_verification_manifest: Path | None = None
    max_repair_attempts: int = 3
    max_deterministic_repair_attempts: int = 4
    repair_mode: RepairMode = RepairMode.DISABLED
    command_timeout_seconds: int = 900
    codegraph_timeout_seconds: int = 900
    allow_dirty_worktree: bool = False
    max_output_characters: int = 20_000
    recipe_catalog_timeout_seconds: int = 15
    recipe_catalog_verify_ssl: bool = True
    dependency_analysis_enabled: bool = True
    dependency_resolution_timeout_seconds: int = 900
    maven_dependency_plugin_version: str = "3.11.0"
    osv_api_url: str = "https://api.osv.dev"
    osv_timeout_seconds: int = 30
    osv_batch_size: int = 1000
    osv_verify_ssl: bool = True
    sonarqube_enabled: bool = True
    sonarqube_image: str = "sonarqube:26.8.0.126808-community"
    sonarqube_image_pull_timeout_seconds: int = 1800
    sonarqube_startup_timeout_seconds: int = 180
    sonarqube_analysis_timeout_seconds: int = 900
    sonarqube_poll_interval_seconds: float = 2.0
    sonarqube_maven_scanner_version: str = "5.5.0.6356"
    sonarqube_gradle_scanner_version: str = "7.2.2.6593"
