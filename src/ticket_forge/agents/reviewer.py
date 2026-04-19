from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

import anthropic

from ticket_forge.models.schemas import CommentReply, FileEdit, PRComment, Ticket

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are a senior developer addressing PR review comments.
For each comment, produce the minimal code fix required.
Follow existing code conventions.\
"""

REVIEW_PROMPT_TEMPLATE = """\
Here is the Jira ticket context:
**{ticket_key}: {ticket_summary}**

The following review comments need to be addressed on this PR.

{comments_block}

Here are the current file contents:
{file_contents_block}

For each comment, provide:
1. A code fix (if applicable)
2. A reply message for the reviewer

Return a JSON object:
{{
  "edits": [
    {{"path": "file.py", "original": null, "updated": "full updated file content"}}
  ],
  "replies": [
    {{"comment_id": 123, "body": "Fixed — good catch, I've updated the null check."}}
  ]
}}

Return ONLY valid JSON, no markdown fences.\
"""


class ReviewerAgent:
    def __init__(self, settings: Settings) -> None:
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self._model = settings.claude_model

    def address_comments(
        self,
        comments: list[PRComment],
        current_files: dict[str, str],
        ticket: Ticket,
    ) -> tuple[list[FileEdit], list[CommentReply]]:
        if not comments:
            return [], []

        # Group comments by file for the prompt
        comments_block_parts: list[str] = []
        for c in comments:
            loc = f" ({c.path}:{c.line})" if c.path else ""
            comments_block_parts.append(f"- Comment #{c.id}{loc} by @{c.user}:\n  {c.body}")
        comments_block = "\n".join(comments_block_parts)

        # Build file contents
        file_blocks: list[str] = []
        for path, content in current_files.items():
            file_blocks.append(f"--- {path} ---\n{content}\n--- end {path} ---")
        file_contents_block = "\n\n".join(file_blocks) if file_blocks else "(no files)"

        user_message = REVIEW_PROMPT_TEMPLATE.format(
            ticket_key=ticket.key,
            ticket_summary=ticket.summary,
            comments_block=comments_block,
            file_contents_block=file_contents_block,
        )

        logger.info("Requesting review fixes from Claude for %d comments", len(comments))
        response = self._client.messages.create(
            model=self._model,
            max_tokens=16384,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
        )

        text = response.content[0].text
        data = json.loads(self._strip_json_fences(text))

        edits = [
            FileEdit(path=e["path"], original=e.get("original"), updated=e["updated"])
            for e in data.get("edits", [])
        ]
        replies = [
            CommentReply(comment_id=r["comment_id"], body=r["body"])
            for r in data.get("replies", [])
        ]

        logger.info("Generated %d edits and %d replies", len(edits), len(replies))
        return edits, replies

    @staticmethod
    def _strip_json_fences(text: str) -> str:
        text = text.strip()
        if text.startswith("```json"):
            text = text[7:]
        elif text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        return text.strip()
