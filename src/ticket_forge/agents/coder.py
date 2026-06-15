"""CoderAgent — the AI brain of ticket-forge.

This agent communicates with the Anthropic Claude API to perform three tasks:

1. **Planning** — Given a Jira ticket and repo file tree, Claude decides which
   files to read, create, and edit.  Returns a structured JSON plan.

2. **Code generation** — Given the plan and actual file contents, Claude writes
   the code changes.  Returns a list of FileEdit objects.

3. **Review-comment fixing** — Given PR review comments and current file
   contents, Claude generates fixes.  Returns a list of FileEdit objects.

All Claude responses are expected as pure JSON.  The `_strip_json_fences()`
helper handles cases where Claude wraps its response in ```json fences.
"""

from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

import anthropic

from ticket_forge.models.schemas import FileEdit, Ticket

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


class CoderAgent:
    """Talks to Claude to plan, generate code, and fix review comments."""
    def __init__(self, settings: Settings) -> None:
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self._model = settings.claude_model
        self._max_files = settings.max_files_per_ticket

    def plan(self, ticket: Ticket, file_tree: str) -> dict[str, Any]:
        """Ask Claude to create an implementation plan for the ticket.

        Returns a dict with keys: plan, files_to_read, files_to_create, files_to_edit.
        """
        prompt = (
            f"You are a senior developer. Given a Jira ticket and a repo file tree, "
            f"produce a JSON plan.\n\n"
            f"Ticket: {ticket.key}\n"
            f"Summary: {ticket.summary}\n"
            f"Description: {ticket.description or 'N/A'}\n"
            f"Acceptance criteria: {ticket.acceptance_criteria or 'N/A'}\n\n"
            f"File tree:\n{file_tree}\n\n"
            f"Respond with ONLY a JSON object with keys: plan, files_to_read, "
            f"files_to_create, files_to_edit."
        )
        msg = self._client.messages.create(
            model=self._model,
            max_tokens=4096,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = self._strip_json_fences(self._extract_text(msg))
        return json.loads(raw)  # type: ignore[no-any-return]

    def generate_edits(
        self,
        ticket: Ticket,
        plan_data: dict[str, Any],
        file_contents: dict[str, str],
        previous_failure: str | None = None,
    ) -> list[FileEdit]:
        """Ask Claude to write the actual code changes based on the plan.

        Sends the plan + relevant file contents as context.  Truncates the
        result to `max_files_per_ticket` to prevent runaway edits.  If
        `previous_failure` is provided, includes it so Claude can correct
        the previous attempt.
        """
        file_context = ""
        for path, content in file_contents.items():
            file_context += f"\n--- {path} ---\n{content}\n"

        retry_block = (
            f"\n\nThe previous attempt failed validation:\n{previous_failure}\n"
            f"Produce edits that fix this failure."
            if previous_failure
            else ""
        )

        prompt = (
            f"You are a senior developer. Implement the following plan.\n\n"
            f"Ticket: {ticket.key} — {ticket.summary}\n"
            f"Plan: {plan_data.get('plan', '')}\n\n"
            f"Existing files:{file_context}{retry_block}\n\n"
            f"Respond with ONLY a JSON array of objects with keys: "
            f"path, original (null for new files), updated (full file content)."
        )
        msg = self._client.messages.create(
            model=self._model,
            max_tokens=8192,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = self._strip_json_fences(self._extract_text(msg))
        edits_data = json.loads(raw)
        edits = [FileEdit(**e) for e in edits_data]

        if len(edits) > self._max_files:
            logger.warning(
                "Claude returned %d edits, truncating to %d", len(edits), self._max_files
            )
            edits = edits[: self._max_files]

        return edits

    def fix_review_comments(
        self,
        comments_context: str,
        file_contents: dict[str, str],
    ) -> list[FileEdit]:
        """Ask Claude to fix PR review comments.

        Sends the review comments + current file contents.  Returns edits
        that address each comment.
        """
        file_context = ""
        for path, content in file_contents.items():
            file_context += f"\n--- {path} ---\n{content}\n"

        prompt = (
            f"You are a senior developer. Fix the following PR review comments.\n\n"
            f"Review comments:\n{comments_context}\n\n"
            f"Current files:{file_context}\n\n"
            f"Respond with ONLY a JSON array of objects with keys: "
            f"path, original (current content or null), updated (fixed content)."
        )
        msg = self._client.messages.create(
            model=self._model,
            max_tokens=8192,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = self._strip_json_fences(self._extract_text(msg))
        return [FileEdit(**e) for e in json.loads(raw)]

    @staticmethod
    def _extract_text(msg: anthropic.types.Message) -> str:
        """Return the text of the first text block in a Claude response.

        The Anthropic SDK types ``content`` as a union of many block kinds
        (thinking, tool-use, code-execution results, …), so reading ``.text``
        off ``content[0]`` blindly is both a mypy error and a latent crash if
        the first block isn't text.  Narrow to ``TextBlock`` and fail loudly
        if the response carries no text at all.
        """
        for block in msg.content:
            if isinstance(block, anthropic.types.TextBlock):
                return block.text
        raise ValueError("Claude response contained no text block")

    @staticmethod
    def _strip_json_fences(text: str) -> str:
        """Remove ```json ... ``` fences that Claude sometimes wraps around JSON output."""
        text = text.strip()
        text = re.sub(r"^```(?:json)?\s*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
        return text
