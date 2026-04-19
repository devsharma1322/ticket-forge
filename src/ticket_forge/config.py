from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Anthropic
    anthropic_api_key: str
    claude_model: str = "claude-sonnet-4-20250514"

    # GitHub
    github_token: str
    github_webhook_secret: str = ""

    # Jira
    jira_url: str
    jira_email: str
    jira_api_token: str

    # Target repository
    target_repo_url: str
    target_repo_default_branch: str = "main"
    target_repo_local_path: str = "./workdir/repo"

    # Limits
    max_edit_retries: int = Field(default=3, ge=1, le=10)
    max_files_per_ticket: int = Field(default=20, ge=1, le=100)

    # Optional commands
    test_command: str = ""
    lint_command: str = ""


def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
