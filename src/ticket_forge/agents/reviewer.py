"""ReviewerAgent — validates generated code edits before they are committed.

Currently performs a basic sanity check (are there any edits at all?), but
designed to be extended with:

- Running project test suites (via `TEST_COMMAND`)
- Running linters (via `LINT_COMMAND`)
- Static analysis on the generated code

The Orchestrator calls `validate()` after the CoderAgent generates edits
and before committing, giving this agent a chance to reject bad output.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ticket_forge.config import Settings
    from ticket_forge.models.schemas import FileEdit

logger = logging.getLogger(__name__)


class ReviewerAgent:
    """Validates code edits before they get committed and pushed."""

    def __init__(self, settings: Settings) -> None:
        self._test_command = settings.test_command    # e.g. "pytest"
        self._lint_command = settings.lint_command    # e.g. "ruff check ."

    def validate(self, edits: list[FileEdit]) -> bool:
        """Return True if the edits look sane and should be committed."""
        if not edits:
            logger.warning("No edits to validate")
            return False
        logger.info("Validated %d edit(s)", len(edits))
        return True
