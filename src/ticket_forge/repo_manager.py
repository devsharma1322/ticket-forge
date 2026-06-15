"""Local Git repository manager.

Handles all Git operations on the target repository: cloning, branching,
reading files, applying code edits, and committing/pushing changes.
Uses GitPython for Git operations and plain pathlib for file I/O.
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from git import Repo

if TYPE_CHECKING:
    from ticket_forge.config import Settings
    from ticket_forge.models.schemas import FileEdit

logger = logging.getLogger(__name__)


class RepoManager:
    """Manages the local clone of the target repository."""
    def __init__(self, settings: Settings) -> None:
        self._url = settings.target_repo_url
        self._default_branch = settings.target_repo_default_branch
        self.local_path = settings.target_repo_local_path
        self._repo: Repo | None = None

    def clone_or_pull(self) -> None:
        """Clone the repo if it doesn't exist locally, or pull latest changes."""
        if Path(self.local_path, ".git").exists():
            self._repo = Repo(self.local_path)
            origin = self._repo.remotes.origin
            origin.fetch()
            self._repo.heads[self._default_branch].checkout()
            origin.pull()
            logger.info("Pulled latest on %s", self._default_branch)
        else:
            self._repo = Repo.clone_from(self._url, self.local_path)
            logger.info("Cloned repo to %s", self.local_path)

    def create_branch(self, branch_name: str) -> None:
        """Check out `branch_name`, creating it from the default branch if needed.

        Idempotent: re-running for an existing branch resets it to the latest
        default branch and checks it out, rather than failing.
        """
        assert self._repo is not None
        self._repo.heads[self._default_branch].checkout()
        if branch_name in [h.name for h in self._repo.heads]:
            self._repo.heads[branch_name].checkout()
            logger.info("Checked out existing branch %s", branch_name)
        else:
            new_branch = self._repo.create_head(branch_name)
            new_branch.checkout()
            logger.info("Created and checked out branch %s", branch_name)

    def checkout_branch(self, branch_name: str) -> None:
        """Check out an existing branch, fetching from origin if it isn't local yet."""
        assert self._repo is not None
        origin = self._repo.remotes.origin
        origin.fetch()
        if branch_name in [h.name for h in self._repo.heads]:
            self._repo.heads[branch_name].checkout()
        else:
            remote_ref = f"origin/{branch_name}"
            self._repo.git.checkout("-b", branch_name, remote_ref)
        logger.info("Checked out branch %s", branch_name)

    def get_file_tree(self, max_depth: int = 4) -> str:
        """Return an indented text representation of the repo's file tree.

        This is sent to Gemini as context so it can understand the project
        structure and decide which files to read/edit.
        """
        lines: list[str] = []
        root = Path(self.local_path)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            depth = Path(dirpath).relative_to(root).parts
            if len(depth) >= max_depth:
                dirnames.clear()
                continue
            indent = "  " * len(depth)
            for fname in sorted(filenames):
                if not fname.startswith("."):
                    lines.append(f"{indent}{fname}")
        return "\n".join(lines)

    def read_files(self, paths: list[str]) -> dict[str, str]:
        """Read the contents of the given repo-relative paths.

        Returns a dict of {path: content}.  Missing files are skipped with a warning.
        """
        result: dict[str, str] = {}
        for p in paths:
            full = Path(self.local_path) / p
            if full.is_file():
                result[p] = full.read_text(encoding="utf-8")
            else:
                logger.warning("File not found: %s", full)
        return result

    def apply_edits(self, edits: list[FileEdit]) -> None:
        """Write each FileEdit's updated content to disk, creating directories as needed."""
        for edit in edits:
            full = Path(self.local_path) / edit.path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(edit.updated, encoding="utf-8")
            logger.info("Wrote %s", edit.path)

    def commit_and_push(self, message: str, branch: str) -> None:
        """Stage all changes, commit with the given message, and push the branch."""
        assert self._repo is not None
        self._repo.git.add(A=True)
        self._repo.index.commit(message)
        self._repo.remotes.origin.push(branch)
        logger.info("Pushed branch %s", branch)

    def run_command(self, command: str) -> tuple[int, str]:
        """Run a shell command in the repo directory (e.g. tests or lint)."""
        result = subprocess.run(
            command,
            shell=True,
            cwd=self.local_path,
            capture_output=True,
            text=True,
            timeout=300,
        )
        output = result.stdout + result.stderr
        return result.returncode, output
