"""ReviewerAgent — validates generated code edits before they are committed.

Runs the project's configured test and lint commands (`TEST_COMMAND` and
`LINT_COMMAND`) against the working tree after edits have been applied.
The Orchestrator calls `validate()` after `apply_edits` and before
`commit_and_push`, and retries generation if validation fails.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ticket_forge.config import Settings
    from ticket_forge.models.schemas import FileEdit
    from ticket_forge.repo_manager import RepoManager

logger = logging.getLogger(__name__)


class ReviewerAgent:
    """Validates code edits before they get committed and pushed."""

    def __init__(self, settings: Settings) -> None:
        self._test_command = settings.test_command
        self._lint_command = settings.lint_command

    def validate(self, edits: list[FileEdit], repo: RepoManager) -> tuple[bool, str]:
        """Return (ok, output) for the applied edits.

        Runs the configured lint and test commands inside the repo.  When no
        commands are configured, validation passes as long as there is at
        least one edit.  Output from the failing command is returned so the
        Orchestrator can feed it back to Claude on retry.
        """
        if not edits:
            return False, "No edits to validate"

        for label, command in (("lint", self._lint_command), ("test", self._test_command)):
            if not command:
                continue
            code, output = repo.run_command(command)
            if code != 0:
                logger.warning("%s failed (exit %d): %s", label, code, output[-500:])
                return False, f"{label} failed (exit {code}):\n{output}"
            logger.info("%s passed", label)

        return True, ""
