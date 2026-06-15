"""Orchestrator — the central coordinator of ticket-forge.

The Orchestrator wires together all the components (clients, agents, repo
manager) and drives the two main workflows:

1. `run_ticket()` — Ticket → Code → PR
2. `fix_comments()` — PR review comments → Fixes → Push

It is used by both the CLI and the webhook server.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from ticket_forge.agents.coder import CoderAgent
from ticket_forge.agents.reviewer import ReviewerAgent
from ticket_forge.clients.github_client import DraftPRNotSupportedError, GitHubClient
from ticket_forge.clients.jira_client import JiraClient
from ticket_forge.repo_manager import RepoManager

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


class Orchestrator:
    """Coordinates the full ticket→PR and fix-comments workflows."""
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jira = JiraClient(settings)
        self._github = GitHubClient(settings)
        self._coder = CoderAgent(settings)
        self._reviewer = ReviewerAgent(settings)
        self._repo = RepoManager(settings)
        self._max_retries = settings.max_edit_retries

    def run_ticket(
        self,
        ticket_key: str,
        dry_run: bool = False,
        draft: bool = True,
        on_draft_unsupported: Callable[[], bool] | None = None,
    ) -> str | None:
        """Execute the full ticket→PR flow.

        Steps: fetch ticket → clone repo → plan with Gemini → generate code →
        apply edits → validate (lint/tests, retried up to `max_edit_retries`
        times) → commit & push → open PR → transition Jira status.

        If `dry_run` is True, edits are applied locally but nothing is pushed
        or committed.  Returns the PR URL on success, or None for dry runs.

        When `draft` is True (default) the PR is opened in draft state. If the
        target repository rejects draft PRs, `on_draft_unsupported` is invoked
        — it should return True to retry as a regular PR, or False to leave
        the branch pushed but skip PR creation. If the callback is not
        provided, `DraftPRNotSupportedError` is re-raised.
        """
        ticket = self._jira.get_ticket(ticket_key)
        logger.info("Working on %s: %s", ticket.key, ticket.summary)

        if not dry_run:
            self._jira.transition_ticket(ticket_key, "In Progress")

        self._repo.clone_or_pull()
        branch = f"ticket-forge/{ticket_key}"
        self._repo.create_branch(branch)

        file_tree = self._repo.get_file_tree()
        plan = self._coder.plan(ticket, file_tree)
        logger.info("Plan: %s", plan.get("plan", ""))

        files_to_read = plan.get("files_to_read", []) + plan.get("files_to_edit", [])
        file_contents = self._repo.read_files(files_to_read)

        previous_failure: str | None = None
        for attempt in range(1, self._max_retries + 1):
            edits = self._coder.generate_edits(
                ticket, plan, file_contents, previous_failure=previous_failure
            )
            self._repo.apply_edits(edits)
            ok, output = self._reviewer.validate(edits, self._repo)
            if ok:
                break
            logger.warning("Validation failed on attempt %d/%d", attempt, self._max_retries)
            previous_failure = output
            file_contents = self._repo.read_files(files_to_read)
        else:
            raise RuntimeError(
                f"Edits failed validation after {self._max_retries} attempts: {previous_failure}"
            )

        if dry_run:
            logger.info("Dry run — skipping commit, push, and PR creation")
            return None

        message = f"feat({ticket_key}): {ticket.summary}"
        self._repo.commit_and_push(message, branch)

        pr_kwargs = dict(
            branch=branch,
            title=f"[{ticket_key}] {ticket.summary}",
            body=(
                f"Resolves [{ticket_key}]({self._settings.jira_url}/browse/{ticket_key})\n\n"
                f"## Description\n{ticket.description or 'N/A'}\n\n"
                f"## Plan\n{plan.get('plan', '')}"
            ),
            base=self._settings.target_repo_default_branch,
        )

        try:
            pr = self._github.create_pr(**pr_kwargs, draft=draft)
        except DraftPRNotSupportedError:
            if on_draft_unsupported is None or not on_draft_unsupported():
                raise
            logger.info("Retrying PR as a regular (non-draft) pull request")
            pr = self._github.create_pr(**pr_kwargs, draft=False)

        self._jira.transition_ticket(ticket_key, "In Review")
        return pr.html_url

    def fix_comments(self, pr_number: int) -> int:
        """Fix all review comments on a GitHub PR.

        Steps: fetch comments → clone & check out the PR branch → read
        affected files → ask Gemini to fix → apply edits → commit & push →
        reply to each comment thread.

        Returns the number of comments addressed.
        """
        comments = self._github.get_pr_comments(pr_number)
        if not comments:
            logger.info("No review comments on PR #%d", pr_number)
            return 0

        branch = self._github.get_pr_branch(pr_number)
        self._repo.clone_or_pull()
        self._repo.checkout_branch(branch)

        affected_paths = list({c.path for c in comments})
        file_contents = self._repo.read_files(affected_paths)

        comments_context = "\n".join(
            f"- {c.path}:{c.line}: {c.body}" for c in comments
        )
        edits = self._coder.fix_review_comments(comments_context, file_contents)
        self._repo.apply_edits(edits)

        self._repo.commit_and_push(f"fix: address PR #{pr_number} review comments", branch)

        for c in comments:
            self._github.reply_to_comment(pr_number, c.id, "Fixed in latest push.")

        return len(comments)

    @staticmethod
    def _extract_ticket_key(branch_name: str) -> str | None:
        """Extract a Jira ticket key (e.g. 'PROJ-123') from a branch name."""
        match = re.search(r"([A-Z][A-Z0-9]+-\d+)", branch_name)
        return match.group(1) if match else None
