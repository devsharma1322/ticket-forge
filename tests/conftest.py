from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from anthropic.types import TextBlock

from ticket_forge.config import Settings
from ticket_forge.models.schemas import Ticket


@pytest.fixture()
def mock_settings() -> Settings:
    with patch.dict(
        "os.environ",
        {
            "ANTHROPIC_API_KEY": "test-key",
            "GITHUB_TOKEN": "ghp_test",
            "GITHUB_WEBHOOK_SECRET": "test-secret",
            "JIRA_URL": "https://test.atlassian.net",
            "JIRA_EMAIL": "test@example.com",
            "JIRA_API_TOKEN": "jira-test-token",
            "TARGET_REPO_URL": "https://github.com/test-org/test-repo.git",
            "TARGET_REPO_DEFAULT_BRANCH": "main",
            "TARGET_REPO_LOCAL_PATH": "/tmp/ticket-forge-test/repo",
        },
    ):
        yield Settings()  # type: ignore[call-arg]


@pytest.fixture()
def sample_ticket() -> Ticket:
    return Ticket(
        key="PROJ-42",
        summary="Add user authentication endpoint",
        description="Create a POST /auth/login endpoint that accepts email and password.",
        acceptance_criteria="- Returns JWT token on success\n- Returns 401 on failure",
        labels=["backend", "auth"],
    )


@pytest.fixture()
def mock_anthropic_response() -> MagicMock:
    """Create a mock Anthropic API response with a real TextBlock content."""
    mock_response = MagicMock()
    mock_response.content = [TextBlock(type="text", text="mock response", citations=None)]
    return mock_response
