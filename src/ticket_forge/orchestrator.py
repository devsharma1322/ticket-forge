from __future__ import annotations

import logging
import re
import subprocess

from ticket_forge.agents.coder import CoderAgent
from ticket_forge.agents.reviewer import ReviewerAgent
from ticket_forge.clients.github_client import GitHubClient
from ticket_forge.clients.jira_client import JiraClient
from ticket_forge.config import Settings
from ticket_forge.models.schemas import FileEdit
from ticket_forge.repo.manager import RepoManager

logger = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.jira = JiraClient(settings)
        self.github = GitHubClient(settings)
        self.repo_mgr = RepoManager(settings)
        self.coder = CoderAgent(settings)
        self.reviewer = ReviewerAgent(settings)

    # ── Main workflow: ticket → PR ───────────────────────────────────────

    def run_ticket(self, ticket_key: str, dry_run: bool = False) -> str | None:
        """End-to-end: fetch ticket, code, push, open PR. Returns PR URL or None."""
        # 1. Fetch ticket
        ticket = self.jira.get_ticket(ticket_key)
        logger.info("Working on: %s — %s", ticket.key, ticket.summary)

        # 2. Transition to In Progress
        if not dry_run:
            self.jira.transition_ticket(ticket.key, "In Progress")

        # 3. Clone / pull repo
        self.repo_mgr.clone_or_pull()

        # 4. Create branch
        branch_name = f"ticket-forge/{ticket.key}"
        self.repo_mgr.create_branch(branch_name)

        # 5. Plan
        repo_tree = self.repo_mgr.get_file_tree()
        plan_data = self.coder.plan(ticket, repo_tree)

        # 6. Read relevant files
        files_to_read = plan_data.get("files_to_read", []) + plan_data.get("files_to_edit", [])
        file_contents = self.repo_mgr.read_files(list(set(files_to_read)))

        # 7. Generate edits
        edits = self.coder.generate_edits(ticket, plan_data, file_contents)

        if dry_run:
            logger.info("[DRY RUN] Would apply %d edits:", len(edits))
            for e in edits:
                logger.info("  %s (%d chars)", e.path, len(e.updated))
            return None

        # 8. Apply edits
        self.repo_mgr.apply_edits(edits)

        # 9. Run tests/lint with retry loop
        edits = self._run_checks_with_retries(ticket, edits)

        # 10. Commit + push
        commit_msg = f"[{ticket.key}] {ticket.summary}\n\nAutomated by ticket-forge"
        self.repo_mgr.commit_and_push(commit_msg, branch_name)

        # 11. Create PR
        pr_body = self._build_pr_body(ticket, plan_data)
        pr = self.github.create_pr(
            branch=branch_name,
            title=f"[{ticket.key}] {ticket.summary}",
            body=pr_body,
            base=self.settings.target_repo_default_branch,
        )

        # 12. Transition to In Review + add Jira comment
        self.jira.transition_ticket(ticket.key, "In Review")
        self.jira.add_comment(ticket.key, f"PR raised: {pr.html_url}")

        logger.info("Done! PR: %s", pr.html_url)
        return pr.html_url

    # ── Fix PR comments workflow ─────────────────────────────────────────

    def fix_comments(self, pr_number: int, dry_run: bool = False) -> int:
        """Address review comments on a PR. Returns number of comments fixed."""
        # 1. Fetch comments
        comments = self.github.get_pr_comments(pr_number)
        if not comments:
            logger.info("No review comments to address on PR #%d", pr_number)
            return 0

        logger.info("Found %d review comments on PR #%d", len(comments), pr_number)

        # 2. Extract ticket key from branch name
        branch = self.github.get_pr_branch(pr_number)
        ticket_key = self._extract_ticket_key(branch)
        ticket = self.jira.get_ticket(ticket_key) if ticket_key else None

        if not ticket:
            from ticket_forge.models.schemas import Ticket

            pr_obj = self.github.get_pr(pr_number)
            ticket = Ticket(key="UNKNOWN", summary=pr_obj.title)

        # 3. Clone + checkout PR branch
        self.repo_mgr.clone_or_pull()
        self.repo_mgr.checkout_branch(branch)

        # 4. Read files referenced in comments
        paths = list({c.path for c in comments if c.path})
        current_files = self.repo_mgr.read_files(paths)

        # 5. Ask reviewer agent
        edits, replies = self.reviewer.address_comments(comments, current_files, ticket)

        if dry_run:
            logger.info("[DRY RUN] Would apply %d edits, %d replies", len(edits), len(replies))
            return len(replies)

        # 6. Apply edits + commit + push
        if edits:
            self.repo_mgr.apply_edits(edits)
            self.repo_mgr.commit_and_push(
                f"Address review comments on PR #{pr_number}\n\nAutomated by ticket-forge",
                branch,
            )

        # 7. Reply to comment threads
        for reply in replies:
            self.github.reply_to_comment(pr_number, reply.comment_id, reply.body)

        logger.info("Addressed %d comments on PR #%d", len(replies), pr_number)
        return len(replies)

    # ── Helpers ───────────────────────────────────────────────────────────

    def _run_checks_with_retries(
        self,
        ticket: "ticket_forge.models.schemas.Ticket",  # noqa: F821
        edits: list[FileEdit],
    ) -> list[FileEdit]:
        """Run configured test/lint commands, retrying via Claude on failure."""
        for attempt in range(1, self.settings.max_edit_retries + 1):
            error_output = self._run_checks()
            if error_output is None:
                return edits

            logger.warning("Check failed (attempt %d/%d)", attempt, self.settings.max_edit_retries)
            if attempt == self.settings.max_edit_retries:
                logger.error("Max retries reached — pushing with known failures")
                return edits

            # Read current file state and ask Claude to fix
            paths = [e.path for e in edits]
            current = self.repo_mgr.read_files(paths)
            edits = self.coder.fix_from_errors(ticket, edits, error_output, current)
            self.repo_mgr.apply_edits(edits)

        return edits

    def _run_checks(self) -> str | None:
        """Run lint + test commands. Returns combined error output, or None if all pass."""
        errors: list[str] = []
        for cmd in [self.settings.lint_command, self.settings.test_command]:
            if not cmd:
                continue
            result = subprocess.run(
                cmd,
                shell=True,
                cwd=self.repo_mgr.local_path,
                capture_output=True,
                text=True,
                timeout=300,
            )
            if result.returncode != 0:
                errors.append(f"$ {cmd}\n{result.stdout}\n{result.stderr}")
        return "\n\n".join(errors) if errors else None

    @staticmethod
    def _extract_ticket_key(branch: str) -> str | None:
        match = re.search(r"ticket-forge/([A-Z]+-\d+)", branch)
        if match:
            return match.group(1)
        # Fallback: look for any JIRA-like key
        match = re.search(r"([A-Z]{2,}-\d+)", branch)
        return match.group(1) if match else None

    @staticmethod
    def _build_pr_body(ticket: "ticket_forge.models.schemas.Ticket", plan_data: dict) -> str:  # noqa: F821
        lines = [
            f"## [{ticket.key}] {ticket.summary}",
            "",
            f"**Jira ticket**: {ticket.key}",
            "",
            "### What changed",
            "",
            plan_data.get("plan", "See commits for details."),
            "",
            "---",
            "*This PR was automatically generated by [ticket-forge](https://github.com/your-org/ticket-forge).*",
        ]
        return "\n".join(lines)
