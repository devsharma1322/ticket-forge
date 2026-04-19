"""Application configuration.

All settings are loaded from environment variables or a `.env` file using
pydantic-settings.  See `.env.example` for the full list of supported variables.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Anthropic / Claude ──────────────────────────────────────────────
    anthropic_api_key: str = ""              # Required — Anthropic API key (paid)
    claude_model: str = "claude-sonnet-4-20250514"  # Claude model used for code generation
    max_files_per_ticket: int = 20           # Safety cap: max files Claude can edit per ticket
    max_edit_retries: int = 3                # How many times to retry if tests fail after edits

    # ── GitHub ──────────────────────────────────────────────────────────
    github_token: str = ""                   # Required — GitHub PAT for PR creation
    github_webhook_secret: str = ""          # Optional — HMAC secret for webhook signature verification

    # ── Jira ────────────────────────────────────────────────────────────
    jira_url: str = ""                       # Required — e.g. https://your-instance.atlassian.net
    jira_email: str = ""                     # Required — account email for basic auth
    jira_api_token: str = ""                 # Required — API token from Atlassian

    # ── Target repository ───────────────────────────────────────────────
    target_repo_url: str = ""                # Required — HTTPS clone URL of the repo to work on
    target_repo_default_branch: str = "main" # Base branch for feature branches and PRs
    target_repo_local_path: str = "/tmp/ticket-forge/repo"  # Where the repo is cloned locally

    # ── Optional validation commands ────────────────────────────────────
    test_command: str = ""                   # e.g. "pytest" — run after applying edits
    lint_command: str = ""                   # e.g. "ruff check ." — run after applying edits

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}
