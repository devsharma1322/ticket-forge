from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

import anthropic

from ticket_forge.models.schemas import FileEdit, Ticket

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are a senior software developer working on a codebase.
You will receive a Jira ticket and repository context.
Your job is to produce minimal, focused, correct code changes that satisfy the ticket requirements.
Do NOT touch files or code unrelated to the ticket.
Always follow existing code conventions in the repository.\
"""

PLAN_PROMPT_TEMPLATE = """\
Here is the repository file tree:
```
{repo_tree}
```

Here is the Jira ticket to implement:

**{ticket_key}: {ticket_summary}**

Description:
{ticket_description}

{acceptance_section}

Analyze the ticket and repository structure. Return a JSON object with:
- "plan": A concise step-by-step plan of what to change
- "files_to_read": A list of existing file paths you need to read before making changes
- "files_to_create": A list of new file paths to create (if any)
- "files_to_edit": A list of existing file paths to modify

Return ONLY valid JSON, no markdown fences.\
"""

EDIT_PROMPT_TEMPLATE = """\
Here is the plan you created:
{plan}

Here are the current contents of the relevant files:
{file_contents_block}

Now produce the code changes. Return a JSON array of edits:
[
  {{
    "path": "relative/path/to/file.py",
    "original": null,
    "updated": "full new file content"
  }}
]

- For NEW files: set "original" to null, "updated" to the full file content.
- For EDITED files: set "original" to null (we'll overwrite), "updated" to the complete updated file content.
- Return the COMPLETE file content in "updated", not just the diff.
- Return ONLY valid JSON, no markdown fences.\
"""


class CoderAgent:
    def __init__(self, settings: Settings) -> None:
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self._model = settings.claude_model
        self._max_files = settings.max_files_per_ticket

    def plan(self, ticket: Ticket, repo_tree: str) -> dict:
        acceptance_section = ""
        if ticket.acceptance_criteria:
            acceptance_section = f"Acceptance Criteria:\n{ticket.acceptance_criteria}"

        user_message = PLAN_PROMPT_TEMPLATE.format(
            repo_tree=repo_tree,
            ticket_key=ticket.key,
            ticket_summary=ticket.summary,
            ticket_description=ticket.description or "(no description)",
            acceptance_section=acceptance_section,
        )

        logger.info("Requesting plan from Claude for %s", ticket.key)
        response = self._client.messages.create(
            model=self._model,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
        )

        text = response.content[0].text
        plan_data = json.loads(self._strip_json_fences(text))
        logger.info("Plan: %s", plan_data.get("plan", ""))
        return plan_data

    def generate_edits(
        self,
        ticket: Ticket,
        plan_data: dict,
        file_contents: dict[str, str],
    ) -> list[FileEdit]:
        # Build file contents block
        blocks: list[str] = []
        for path, content in file_contents.items():
            blocks.append(f"--- {path} ---\n{content}\n--- end {path} ---")
        file_contents_block = "\n\n".join(blocks) if blocks else "(no existing files)"

        user_message = EDIT_PROMPT_TEMPLATE.format(
            plan=json.dumps(plan_data, indent=2),
            file_contents_block=file_contents_block,
        )

        messages = [
            {
                "role": "user",
                "content": (
                    f"Ticket: {ticket.key} - {ticket.summary}\n"
                    f"Description: {ticket.description}\n\n"
                    f"{user_message}"
                ),
            }
        ]

        logger.info("Requesting edits from Claude for %s", ticket.key)
        response = self._client.messages.create(
            model=self._model,
            max_tokens=16384,
            system=SYSTEM_PROMPT,
            messages=messages,
        )

        text = response.content[0].text
        edits_raw = json.loads(self._strip_json_fences(text))

        edits: list[FileEdit] = []
        for item in edits_raw:
            if len(edits) >= self._max_files:
                logger.warning("Reached max files limit (%d), truncating edits", self._max_files)
                break
            edits.append(
                FileEdit(
                    path=item["path"],
                    original=item.get("original"),
                    updated=item["updated"],
                )
            )

        logger.info("Generated %d file edits", len(edits))
        return edits

    def fix_from_errors(
        self,
        ticket: Ticket,
        edits: list[FileEdit],
        error_output: str,
        file_contents: dict[str, str],
    ) -> list[FileEdit]:
        """Given test/lint errors, ask Claude to fix the code."""
        blocks: list[str] = []
        for path, content in file_contents.items():
            blocks.append(f"--- {path} ---\n{content}\n--- end {path} ---")

        user_message = (
            f"The previous changes for ticket {ticket.key} caused these errors:\n\n"
            f"```\n{error_output}\n```\n\n"
            f"Current file contents:\n{chr(10).join(blocks)}\n\n"
            "Fix the errors. Return a JSON array of edits in the same format:\n"
            '[{{"path": "...", "original": null, "updated": "full file content"}}]\n'
            "Return ONLY valid JSON, no markdown fences."
        )

        response = self._client.messages.create(
            model=self._model,
            max_tokens=16384,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
        )

        text = response.content[0].text
        edits_raw = json.loads(self._strip_json_fences(text))
        return [
            FileEdit(path=item["path"], original=item.get("original"), updated=item["updated"])
            for item in edits_raw
        ]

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
