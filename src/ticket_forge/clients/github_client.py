from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from github import Github
from github.PullRequest import PullRequest

from ticket_forge.models.schemas import PRComment

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


class GitHubClient:
    def __init__(self, settings: Settings) -> None:
        self._gh = Github(settings.github_token)
        self._token = settings.github_token
        # Derive "owner/repo" from the clone URL
        repo_url = settings.target_repo_url
        # Handle both https and git@ URLs
        if repo_url.endswith(".git"):
            repo_url = repo_url[:-4]
        if "github.com/" in repo_url:
            self._repo_name = repo_url.split("github.com/")[1]
        else:
            self._repo_name = repo_url

    @property
    def repo(self):  # noqa: ANN201
        return self._gh.get_repo(self._repo_name)

    def create_pr(
        self,
        branch: str,
        title: str,
        body: str,
        base: str = "main",
    ) -> PullRequest:
        pr = self.repo.create_pull(title=title, body=body, head=branch, base=base)
        logger.info("Created PR #%d: %s", pr.number, pr.html_url)
        return pr

    def get_pr(self, pr_number: int) -> PullRequest:
        return self.repo.get_pull(pr_number)

    def get_pr_comments(self, pr_number: int) -> list[PRComment]:
        pr = self.repo.get_pull(pr_number)
        comments: list[PRComment] = []
        for review_comment in pr.get_review_comments():
            comments.append(
                PRComment(
                    id=review_comment.id,
                    body=review_comment.body,
                    path=review_comment.path,
                    line=review_comment.line,
                    in_reply_to=getattr(review_comment, "in_reply_to_id", None),
                    user=review_comment.user.login if review_comment.user else "",
                )
            )
        return comments

    def get_pr_diff(self, pr_number: int) -> str:
        """Fetch the unified diff of a pull request."""
        import httpx

        url = f"https://api.github.com/repos/{self._repo_name}/pulls/{pr_number}"
        resp = httpx.get(
            url,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github.v3.diff",
            },
            timeout=30,
        )
        resp.raise_for_status()
        return resp.text

    def reply_to_comment(self, pr_number: int, comment_id: int, body: str) -> None:
        pr = self.repo.get_pull(pr_number)
        pr.create_review_comment_reply(comment_id, body)
        logger.info("Replied to comment %d on PR #%d", comment_id, pr_number)

    def get_pr_branch(self, pr_number: int) -> str:
        pr = self.repo.get_pull(pr_number)
        return pr.head.ref
