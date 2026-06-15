from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from github.GithubException import GithubException

from ticket_forge.clients.github_client import (
    DraftPRNotSupportedError,
    GitHubClient,
    _is_draft_unsupported_error,
)


def _settings() -> MagicMock:
    s = MagicMock()
    s.github_token = "ghp_test"
    s.target_repo_url = "https://github.com/test-org/test-repo.git"
    return s


class TestIsDraftUnsupportedError:
    def test_detects_422_with_draft_in_message(self) -> None:
        exc = GithubException(
            422,
            {"message": "Draft pull requests are not supported in this repository."},
            None,
        )
        assert _is_draft_unsupported_error(exc) is True

    def test_detects_422_with_draft_in_errors_list(self) -> None:
        exc = GithubException(
            422,
            {
                "message": "Validation Failed",
                "errors": [{"message": "Draft pull requests are disabled."}],
            },
            None,
        )
        assert _is_draft_unsupported_error(exc) is True

    def test_ignores_unrelated_422(self) -> None:
        exc = GithubException(422, {"message": "branch not found"}, None)
        assert _is_draft_unsupported_error(exc) is False

    def test_ignores_non_422(self) -> None:
        exc = GithubException(500, {"message": "draft anything"}, None)
        assert _is_draft_unsupported_error(exc) is False


class TestCreatePrDraftHandling:
    @patch("ticket_forge.clients.github_client.Github")
    def test_create_pr_raises_draft_not_supported(self, mock_github_cls: MagicMock) -> None:
        repo = mock_github_cls.return_value.get_repo.return_value
        repo.create_pull.side_effect = GithubException(
            422, {"message": "Draft pull requests are not supported"}, None
        )

        client = GitHubClient(_settings())
        with pytest.raises(DraftPRNotSupportedError):
            client.create_pr(branch="b", title="t", body="b", draft=True)

    @patch("ticket_forge.clients.github_client.Github")
    def test_create_pr_propagates_other_github_errors(
        self, mock_github_cls: MagicMock
    ) -> None:
        repo = mock_github_cls.return_value.get_repo.return_value
        repo.create_pull.side_effect = GithubException(
            422, {"message": "Branch missing"}, None
        )

        client = GitHubClient(_settings())
        with pytest.raises(GithubException):
            client.create_pr(branch="b", title="t", body="b", draft=True)

    @patch("ticket_forge.clients.github_client.Github")
    def test_create_pr_success_returns_pr(self, mock_github_cls: MagicMock) -> None:
        repo = mock_github_cls.return_value.get_repo.return_value
        pr = MagicMock(number=7, html_url="https://github.com/x/y/pull/7")
        repo.create_pull.return_value = pr

        client = GitHubClient(_settings())
        result = client.create_pr(branch="b", title="t", body="b", draft=True)
        assert result is pr
        repo.create_pull.assert_called_once_with(
            title="t", body="b", head="b", base="main", draft=True
        )
