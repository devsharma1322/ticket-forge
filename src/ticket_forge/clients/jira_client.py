from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from jira import JIRA

from ticket_forge.models.schemas import Ticket

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


class JiraClient:
    def __init__(self, settings: Settings) -> None:
        self._jira = JIRA(
            server=settings.jira_url,
            basic_auth=(settings.jira_email, settings.jira_api_token),
        )

    def get_ticket(self, key: str) -> Ticket:
        issue = self._jira.issue(key)
        fields = issue.fields
        description = getattr(fields, "description", "") or ""
        # Try to extract acceptance criteria from a custom field or description
        acceptance = ""
        if hasattr(fields, "customfield_10035"):
            acceptance = getattr(fields, "customfield_10035", "") or ""
        labels = list(getattr(fields, "labels", []) or [])
        return Ticket(
            key=issue.key,
            summary=fields.summary,
            description=description,
            acceptance_criteria=acceptance,
            labels=labels,
        )

    def get_assigned_tickets(self, assignee: str | None = None) -> list[Ticket]:
        jql = "assignee = currentUser() AND status NOT IN (Done, Closed)"
        if assignee:
            jql = f'assignee = "{assignee}" AND status NOT IN (Done, Closed)'
        issues = self._jira.search_issues(jql, maxResults=50)
        return [
            Ticket(
                key=issue.key,
                summary=issue.fields.summary,
                description=getattr(issue.fields, "description", "") or "",
                labels=list(getattr(issue.fields, "labels", []) or []),
            )
            for issue in issues
        ]

    def transition_ticket(self, key: str, status: str) -> None:
        issue = self._jira.issue(key)
        transitions = self._jira.transitions(issue)
        for t in transitions:
            if t["name"].lower() == status.lower():
                self._jira.transition_issue(issue, t["id"])
                logger.info("Transitioned %s to '%s'", key, status)
                return
        available = [t["name"] for t in transitions]
        logger.warning(
            "Transition '%s' not found for %s. Available: %s", status, key, available
        )

    def add_comment(self, key: str, body: str) -> None:
        self._jira.add_comment(key, body)
        logger.info("Added comment to %s", key)
