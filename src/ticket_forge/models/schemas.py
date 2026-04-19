"""Pydantic data models shared across the application.

These schemas define the structured data that flows between the clients,
agents, and orchestrator.
"""

from __future__ import annotations

from pydantic import BaseModel


class Ticket(BaseModel):
    """A Jira ticket — the starting point for every code generation run."""

    key: str                                  # e.g. "PROJ-123"
    summary: str                              # One-line title from Jira
    description: str | None = None            # Full description body
    acceptance_criteria: str | None = None     # Custom field (customfield_10035)
    labels: list[str] = []                    # Jira labels for context


class FileEdit(BaseModel):
    """A single file change produced by the CoderAgent.

    - `original` is None when creating a new file.
    - `updated` always contains the full file content after the edit.
    """

    path: str                                 # Repo-relative path, e.g. "src/auth/login.py"
    original: str | None = None               # Current content (None = new file)
    updated: str                              # Full content after the edit


class ReviewComment(BaseModel):
    """A GitHub PR review comment that needs to be addressed."""

    id: int                                   # GitHub comment ID (used for replying)
    path: str                                 # File the comment is on
    body: str                                 # The reviewer's comment text
    line: int | None = None                   # Line number in the diff
    diff_hunk: str | None = None              # Surrounding diff context
