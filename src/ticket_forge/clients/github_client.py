"""GitHub API client.

Wraps PyGithub to provide PR creation and review-comment management.
Works with GitHub free tier (public and private repos).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from github import Github
from github.GithubException import GithubException

from ticket_forge.models.schemas import ReviewComment

if TYPE_CHECKING:
    from github.PullRequest import PullRequest

    from ticket_forge.config import Settings


class DraftPRNotSupportedError(RuntimeError):
    """Raised when GitHub refuses to open a draft PR on the target repository.

    Typically happens on private repos that aren't on a plan supporting draft
    PRs (GitHub Free for personal accounts supports drafts on public repos
    only; Team/Enterprise required for private repos).
    """

logger = logging.getLogger(__name__)


class GitHubClient:
    """Thin wrapper around the GitHub REST API via PyGithub."""

    def __init__(self, settings: Settings) -> None:
        self._gh = Github(settings.github_token)
        self._repo_url = settings.target_repo_url
        self._repo_slug = self._parse_repo_slug(self._repo_url)
        self._repo = self._gh.get_repo(self._repo_slug)

    @staticmethod
    def _parse_repo_slug(url: str) -> str:
        """Extract 'owner/repo' from a full GitHub URL."""
        slug = url.removesuffix(".git")
        if "github.com/" in slug:
            slug = slug.split("github.com/")[1]
        return slug

    def create_pr(
        self,
        branch: str,
        title: str,
        body: str,
        base: str = "main",
        draft: bool = False,
    ) -> PullRequest:
        """Open a new pull request from `branch` into `base`.

        When `draft` is True, the PR is opened in draft state. If the target
        repository does not support draft PRs (e.g. a private repo on a plan
        without that feature), `DraftPRNotSupportedError` is raised so the
        caller can decide whether to retry as a regular PR.
        """
        try:
            pr = self._repo.create_pull(
                title=title, body=body, head=branch, base=base, draft=draft
            )
        except GithubException as exc:
            if draft and _is_draft_unsupported_error(exc):
                logger.warning(
                    "Draft PRs are not supported on %s: %s",
                    self._repo_slug,
                    exc.data,
                )
                raise DraftPRNotSupportedError(
                    f"GitHub rejected the draft PR on {self._repo_slug}. "
                    "This repository's plan does not allow draft pull requests."
                ) from exc
            raise
        logger.info(
            "Created %sPR #%d: %s", "draft " if draft else "", pr.number, pr.html_url
        )
        return pr

    def get_pr_branch(self, pr_number: int) -> str:
        """Return the head branch name (head ref) of the given PR."""
        return self._repo.get_pull(pr_number).head.ref

    def get_pr_comments(self, pr_number: int) -> list[ReviewComment]:
        """Fetch all review comments on a PR as ReviewComment models."""
        pr = self._repo.get_pull(pr_number)
        comments: list[ReviewComment] = []
        for c in pr.get_review_comments():
            comments.append(
                ReviewComment(
                    id=c.id,
                    path=c.path,
                    body=c.body,
                    line=c.line,
                    diff_hunk=c.diff_hunk,
                )
            )
        return comments

    def reply_to_comment(self, pr_number: int, comment_id: int, body: str) -> None:
        """Post a reply to an existing review comment thread."""
        pr = self._repo.get_pull(pr_number)
        pr.create_review_comment_reply(comment_id, body)
        logger.info("Replied to comment %d on PR #%d", comment_id, pr_number)


def _is_draft_unsupported_error(exc: GithubException) -> bool:
    """Return True when a GithubException indicates draft PRs are unsupported."""
    if exc.status != 422:
        return False
    data = exc.data or {}
    message = ""
    if isinstance(data, dict):
        message = str(data.get("message", ""))
        for err in data.get("errors", []) or []:
            if isinstance(err, dict):
                message += " " + str(err.get("message", ""))
    return "draft" in message.lower()
