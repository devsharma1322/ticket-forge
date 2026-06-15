from __future__ import annotations

from unittest.mock import MagicMock, patch

from ticket_forge.models.schemas import Ticket
from ticket_forge.orchestrator import Orchestrator


class TestOrchestrator:
    def setup_method(self) -> None:
        self.settings = MagicMock()
        self.settings.anthropic_api_key = "test-key"
        self.settings.claude_model = "claude-sonnet-4-20250514"
        self.settings.github_token = "ghp_test"
        self.settings.github_webhook_secret = ""
        self.settings.jira_url = "https://test.atlassian.net"
        self.settings.jira_email = "test@example.com"
        self.settings.jira_api_token = "test-token"
        self.settings.target_repo_url = "https://github.com/test-org/test-repo.git"
        self.settings.target_repo_default_branch = "main"
        self.settings.target_repo_local_path = "/tmp/test-repo"
        self.settings.max_edit_retries = 3
        self.settings.max_files_per_ticket = 20
        self.settings.test_command = ""
        self.settings.lint_command = ""

    @patch("ticket_forge.orchestrator.RepoManager")
    @patch("ticket_forge.orchestrator.GitHubClient")
    @patch("ticket_forge.orchestrator.JiraClient")
    @patch("ticket_forge.orchestrator.CoderAgent")
    @patch("ticket_forge.orchestrator.ReviewerAgent")
    def test_run_ticket_dry_run(
        self,
        mock_reviewer_cls: MagicMock,
        mock_coder_cls: MagicMock,
        mock_jira_cls: MagicMock,
        mock_github_cls: MagicMock,
        mock_repo_cls: MagicMock,
    ) -> None:
        # Setup mocks
        mock_jira = mock_jira_cls.return_value
        mock_jira.get_ticket.return_value = Ticket(
            key="PROJ-1", summary="Add feature", description="Add new feature"
        )

        mock_repo = mock_repo_cls.return_value
        mock_repo.get_file_tree.return_value = "src/\n  app.py"
        mock_repo.read_files.return_value = {"src/app.py": "# app"}

        mock_coder = mock_coder_cls.return_value
        mock_coder.plan.return_value = {
            "plan": "Add feature",
            "files_to_read": ["src/app.py"],
            "files_to_edit": ["src/app.py"],
        }
        mock_coder.generate_edits.return_value = [
            MagicMock(path="src/app.py", updated="# updated app", original=None)
        ]

        mock_reviewer = mock_reviewer_cls.return_value
        mock_reviewer.validate.return_value = (True, "")

        orch = Orchestrator(self.settings)
        result = orch.run_ticket("PROJ-1", dry_run=True)

        assert result is None
        mock_jira.transition_ticket.assert_not_called()
        mock_repo.commit_and_push.assert_not_called()

    @patch("ticket_forge.orchestrator.RepoManager")
    @patch("ticket_forge.orchestrator.GitHubClient")
    @patch("ticket_forge.orchestrator.JiraClient")
    @patch("ticket_forge.orchestrator.CoderAgent")
    @patch("ticket_forge.orchestrator.ReviewerAgent")
    def test_run_ticket_full_flow(
        self,
        mock_reviewer_cls: MagicMock,
        mock_coder_cls: MagicMock,
        mock_jira_cls: MagicMock,
        mock_github_cls: MagicMock,
        mock_repo_cls: MagicMock,
    ) -> None:
        mock_jira = mock_jira_cls.return_value
        mock_jira.get_ticket.return_value = Ticket(
            key="PROJ-1", summary="Add feature", description="Add new feature"
        )

        mock_repo = mock_repo_cls.return_value
        mock_repo.get_file_tree.return_value = "src/\n  app.py"
        mock_repo.read_files.return_value = {"src/app.py": "# app"}
        mock_repo.local_path = "/tmp/test"

        mock_coder = mock_coder_cls.return_value
        mock_coder.plan.return_value = {
            "plan": "Add feature",
            "files_to_read": ["src/app.py"],
            "files_to_edit": ["src/app.py"],
        }
        mock_coder.generate_edits.return_value = [
            MagicMock(path="src/app.py", updated="# updated app", original=None)
        ]

        mock_github = mock_github_cls.return_value
        mock_pr = MagicMock()
        mock_pr.html_url = "https://github.com/test-org/test-repo/pull/1"
        mock_pr.number = 1
        mock_github.create_pr.return_value = mock_pr

        mock_reviewer = mock_reviewer_cls.return_value
        mock_reviewer.validate.return_value = (True, "")

        orch = Orchestrator(self.settings)
        result = orch.run_ticket("PROJ-1")

        assert result == "https://github.com/test-org/test-repo/pull/1"
        mock_jira.transition_ticket.assert_any_call("PROJ-1", "In Progress")
        mock_jira.transition_ticket.assert_any_call("PROJ-1", "In Review")
        mock_repo.clone_or_pull.assert_called_once()
        mock_repo.create_branch.assert_called_once_with("ticket-forge/PROJ-1")
        mock_repo.apply_edits.assert_called_once()
        mock_repo.commit_and_push.assert_called_once()
        mock_github.create_pr.assert_called_once()
        assert mock_github.create_pr.call_args.kwargs.get("draft") is True

    @patch("ticket_forge.orchestrator.RepoManager")
    @patch("ticket_forge.orchestrator.GitHubClient")
    @patch("ticket_forge.orchestrator.JiraClient")
    @patch("ticket_forge.orchestrator.CoderAgent")
    @patch("ticket_forge.orchestrator.ReviewerAgent")
    def test_run_ticket_draft_unsupported_retries_when_callback_accepts(
        self,
        mock_reviewer_cls: MagicMock,
        mock_coder_cls: MagicMock,
        mock_jira_cls: MagicMock,
        mock_github_cls: MagicMock,
        mock_repo_cls: MagicMock,
    ) -> None:
        from ticket_forge.clients.github_client import DraftPRNotSupportedError

        mock_jira = mock_jira_cls.return_value
        mock_jira.get_ticket.return_value = Ticket(
            key="PROJ-1", summary="Add feature", description="Add feature"
        )
        mock_repo = mock_repo_cls.return_value
        mock_repo.get_file_tree.return_value = ""
        mock_repo.read_files.return_value = {}
        mock_coder = mock_coder_cls.return_value
        mock_coder.plan.return_value = {"plan": "x", "files_to_edit": ["a.py"]}
        mock_coder.generate_edits.return_value = [
            MagicMock(path="a.py", updated="x", original=None)
        ]
        mock_reviewer_cls.return_value.validate.return_value = (True, "")

        mock_github = mock_github_cls.return_value
        regular_pr = MagicMock(html_url="https://github.com/x/y/pull/2", number=2)
        mock_github.create_pr.side_effect = [
            DraftPRNotSupportedError("nope"),
            regular_pr,
        ]

        orch = Orchestrator(self.settings)
        result = orch.run_ticket("PROJ-1", on_draft_unsupported=lambda: True)

        assert result == "https://github.com/x/y/pull/2"
        assert mock_github.create_pr.call_count == 2
        assert mock_github.create_pr.call_args_list[0].kwargs.get("draft") is True
        assert mock_github.create_pr.call_args_list[1].kwargs.get("draft") is False

    @patch("ticket_forge.orchestrator.RepoManager")
    @patch("ticket_forge.orchestrator.GitHubClient")
    @patch("ticket_forge.orchestrator.JiraClient")
    @patch("ticket_forge.orchestrator.CoderAgent")
    @patch("ticket_forge.orchestrator.ReviewerAgent")
    def test_run_ticket_draft_unsupported_raises_when_callback_declines(
        self,
        mock_reviewer_cls: MagicMock,
        mock_coder_cls: MagicMock,
        mock_jira_cls: MagicMock,
        mock_github_cls: MagicMock,
        mock_repo_cls: MagicMock,
    ) -> None:
        import pytest

        from ticket_forge.clients.github_client import DraftPRNotSupportedError

        mock_jira_cls.return_value.get_ticket.return_value = Ticket(
            key="PROJ-1", summary="x", description="x"
        )
        mock_repo_cls.return_value.get_file_tree.return_value = ""
        mock_repo_cls.return_value.read_files.return_value = {}
        mock_coder_cls.return_value.plan.return_value = {
            "plan": "x",
            "files_to_edit": ["a.py"],
        }
        mock_coder_cls.return_value.generate_edits.return_value = [
            MagicMock(path="a.py", updated="x", original=None)
        ]
        mock_reviewer_cls.return_value.validate.return_value = (True, "")
        mock_github_cls.return_value.create_pr.side_effect = DraftPRNotSupportedError(
            "nope"
        )

        orch = Orchestrator(self.settings)
        with pytest.raises(DraftPRNotSupportedError):
            orch.run_ticket("PROJ-1", on_draft_unsupported=lambda: False)
        # Should not have transitioned to "In Review" — only "In Progress".
        for call in mock_jira_cls.return_value.transition_ticket.call_args_list:
            assert call.args[1] != "In Review"

    @patch("ticket_forge.orchestrator.RepoManager")
    @patch("ticket_forge.orchestrator.GitHubClient")
    @patch("ticket_forge.orchestrator.JiraClient")
    @patch("ticket_forge.orchestrator.CoderAgent")
    @patch("ticket_forge.orchestrator.ReviewerAgent")
    def test_fix_comments_no_comments(
        self,
        mock_reviewer_cls: MagicMock,
        mock_coder_cls: MagicMock,
        mock_jira_cls: MagicMock,
        mock_github_cls: MagicMock,
        mock_repo_cls: MagicMock,
    ) -> None:
        mock_github = mock_github_cls.return_value
        mock_github.get_pr_comments.return_value = []

        orch = Orchestrator(self.settings)
        count = orch.fix_comments(42)

        assert count == 0

    def test_extract_ticket_key(self) -> None:
        assert Orchestrator._extract_ticket_key("ticket-forge/PROJ-123") == "PROJ-123"
        assert Orchestrator._extract_ticket_key("feature/PROJ-42-add-auth") == "PROJ-42"
        assert Orchestrator._extract_ticket_key("random-branch") is None
