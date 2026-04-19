from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

import git

from ticket_forge.models.schemas import FileEdit

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


class RepoManager:
    def __init__(self, settings: Settings) -> None:
        self._url = settings.target_repo_url
        self._local_path = Path(settings.target_repo_local_path).resolve()
        self._default_branch = settings.target_repo_default_branch
        self._token = settings.github_token
        self._repo: git.Repo | None = None

    @property
    def repo(self) -> git.Repo:
        if self._repo is None:
            raise RuntimeError("Repository not initialized. Call clone_or_pull() first.")
        return self._repo

    @property
    def local_path(self) -> Path:
        return self._local_path

    def _authenticated_url(self) -> str:
        """Inject token into HTTPS clone URL for push access."""
        url = self._url
        if url.startswith("https://") and "@" not in url:
            url = url.replace("https://", f"https://x-access-token:{self._token}@")
        return url

    def clone_or_pull(self) -> None:
        if self._local_path.exists() and (self._local_path / ".git").is_dir():
            logger.info("Pulling latest changes in %s", self._local_path)
            self._repo = git.Repo(self._local_path)
            self.repo.remotes.origin.fetch()
            self.repo.git.checkout(self._default_branch)
            self.repo.remotes.origin.pull(self._default_branch)
        else:
            logger.info("Cloning %s → %s", self._url, self._local_path)
            self._local_path.mkdir(parents=True, exist_ok=True)
            self._repo = git.Repo.clone_from(self._authenticated_url(), self._local_path)

    def create_branch(self, name: str) -> None:
        self.repo.git.checkout(self._default_branch)
        self.repo.remotes.origin.pull(self._default_branch)
        self.repo.git.checkout("-b", name)
        logger.info("Created and checked out branch '%s'", name)

    def checkout_branch(self, name: str) -> None:
        self.repo.remotes.origin.fetch()
        # Check if branch exists locally
        local_branches = [b.name for b in self.repo.branches]
        if name in local_branches:
            self.repo.git.checkout(name)
        else:
            self.repo.git.checkout("-b", name, f"origin/{name}")
        self.repo.remotes.origin.pull(name)
        logger.info("Checked out branch '%s'", name)

    def apply_edits(self, edits: list[FileEdit]) -> list[str]:
        applied: list[str] = []
        for edit in edits:
            file_path = self._local_path / edit.path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(edit.updated, encoding="utf-8")
            applied.append(edit.path)
            logger.info("Wrote %s", edit.path)
        return applied

    def commit_and_push(self, message: str, branch: str | None = None) -> str:
        self.repo.git.add(A=True)
        if not self.repo.is_dirty(untracked_files=True):
            logger.info("No changes to commit")
            return ""
        self.repo.index.commit(message)
        push_branch = branch or self.repo.active_branch.name
        # Ensure remote URL has auth
        self.repo.remotes.origin.set_url(self._authenticated_url())
        self.repo.remotes.origin.push(push_branch)
        sha = self.repo.head.commit.hexsha[:8]
        logger.info("Pushed %s to %s", sha, push_branch)
        return sha

    def get_file_tree(self, max_depth: int = 4) -> str:
        lines: list[str] = []
        root = self._local_path

        def _walk(path: Path, depth: int, prefix: str = "") -> None:
            if depth > max_depth:
                return
            try:
                entries = sorted(path.iterdir(), key=lambda e: (not e.is_dir(), e.name))
            except PermissionError:
                return
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                if entry.name in {"node_modules", "__pycache__", ".git", "venv", ".venv"}:
                    continue
                lines.append(f"{prefix}{entry.name}{'/' if entry.is_dir() else ''}")
                if entry.is_dir():
                    _walk(entry, depth + 1, prefix + "  ")

        _walk(root, 0)
        return "\n".join(lines)

    def read_file(self, relative_path: str) -> str:
        full = self._local_path / relative_path
        if not full.is_file():
            raise FileNotFoundError(f"{relative_path} not found in repo")
        return full.read_text(encoding="utf-8", errors="replace")

    def read_files(self, paths: list[str]) -> dict[str, str]:
        result: dict[str, str] = {}
        for p in paths:
            try:
                result[p] = self.read_file(p)
            except FileNotFoundError:
                logger.warning("File not found: %s", p)
        return result
