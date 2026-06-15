"""CoderAgent — the AI brain of ticket-forge.

This agent communicates with the Google Gemini API (via the `google-genai`
SDK) to perform three tasks:

1. **Planning** — Given a Jira ticket and repo file tree, Gemini decides which
   files to read, create, and edit.  Returns a structured JSON plan.

2. **Code generation** — Given the plan and actual file contents, Gemini writes
   the code changes.  Returns a list of FileEdit objects.

3. **Review-comment fixing** — Given PR review comments and current file
   contents, Gemini generates fixes.  Returns a list of FileEdit objects.

All Gemini responses are requested with ``response_mime_type="application/json"``
so the model returns parseable JSON.  The :py:meth:`_strip_json_fences` helper
defensively unwraps stray ```json fences should the model still emit them.
"""

from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING, Any

from google import genai
from google.genai import types as genai_types

from ticket_forge.models.schemas import FileEdit, Ticket

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


class CoderAgent:
    """Talks to Gemini to plan, generate code, and fix review comments."""

    def __init__(self, settings: Settings) -> None:
        self._client = genai.Client(api_key=settings.gemini_api_key)
        self._model = settings.gemini_model
        self._max_files = settings.max_files_per_ticket

    def plan(self, ticket: Ticket, file_tree: str) -> dict[str, Any]:
        """Ask Gemini to create an implementation plan for the ticket.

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
        response = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                max_output_tokens=4096,
            ),
        )
        raw = self._strip_json_fences(self._extract_text(response))
        return json.loads(raw)  # type: ignore[no-any-return]

    def generate_edits(
        self,
        ticket: Ticket,
        plan_data: dict[str, Any],
        file_contents: dict[str, str],
        previous_failure: str | None = None,
    ) -> list[FileEdit]:
        """Ask Gemini to write the actual code changes based on the plan.

        Sends the plan + relevant file contents as context.  Truncates the
        result to `max_files_per_ticket` to prevent runaway edits.  If
        `previous_failure` is provided, includes it so Gemini can correct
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
        response = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                max_output_tokens=8192,
            ),
        )
        raw = self._strip_json_fences(self._extract_text(response))
        edits_data = json.loads(raw)
        edits = [FileEdit(**e) for e in edits_data]

        if len(edits) > self._max_files:
            logger.warning(
                "Gemini returned %d edits, truncating to %d", len(edits), self._max_files
            )
            edits = edits[: self._max_files]

        return edits

    def fix_review_comments(
        self,
        comments_context: str,
        file_contents: dict[str, str],
    ) -> list[FileEdit]:
        """Ask Gemini to fix PR review comments.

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
        response = self._client.models.generate_content(
            model=self._model,
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                max_output_tokens=8192,
            ),
        )
        raw = self._strip_json_fences(self._extract_text(response))
        return [FileEdit(**e) for e in json.loads(raw)]

    @staticmethod
    def _extract_text(response: genai_types.GenerateContentResponse) -> str:
        """Return the text content of a Gemini response.

        The Gemini SDK exposes a convenience ``.text`` accessor that
        concatenates all text parts of the first candidate.  We prefer it but
        fall back to walking the candidates/parts structure so a missing text
        block raises a clear error instead of an opaque ``AttributeError``.
        """
        text = getattr(response, "text", None)
        if text:
            return str(text)
        for candidate in getattr(response, "candidates", None) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", None) or []:
                part_text = getattr(part, "text", None)
                if part_text:
                    return str(part_text)
        raise ValueError("Gemini response contained no text content")

    @staticmethod
    def _strip_json_fences(text: str) -> str:
        """Remove ```json ... ``` fences that Gemini sometimes wraps around JSON output."""
        text = text.strip()
        text = re.sub(r"^```(?:json)?\s*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text)
        return text
