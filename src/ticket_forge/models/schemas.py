from __future__ import annotations

from pydantic import BaseModel


class Ticket(BaseModel):
    key: str
    summary: str
    description: str = ""
    acceptance_criteria: str = ""
    labels: list[str] = []


class FileEdit(BaseModel):
    path: str
    original: str | None = None
    updated: str


class PRComment(BaseModel):
    id: int
    body: str
    path: str | None = None
    line: int | None = None
    in_reply_to: int | None = None
    user: str = ""


class CommentReply(BaseModel):
    comment_id: int
    body: str
