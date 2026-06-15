"""Jira API client.

Wraps the `jira` library to provide ticket fetching, listing, and status
transitions.  Uses basic auth (email + API token) which works with both
Jira Cloud free and paid tiers.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from jira import JIRA

from ticket_forge.models.schemas import Ticket

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


class JiraClient:
    """Thin wrapper around the Jira REST API."""

    def __init__(self, settings: Settings) -> None:
        self._jira = JIRA(
            server=settings.jira_url,
            basic_auth=(settings.jira_email, settings.jira_api_token),
        )

    def get_ticket(self, ticket_key: str) -> Ticket:
        """Fetch a single Jira issue and return it as a Ticket model."""
        issue = self._jira.issue(ticket_key)
        # customfield_10035 is the "Acceptance Criteria" custom field (may vary by instance)
        acceptance = getattr(issue.fields, "customfield_10035", None)
        return Ticket(
            key=issue.key,
            summary=issue.fields.summary,
            description=issue.fields.description,
            acceptance_criteria=acceptance,
            labels=list(issue.fields.labels),
        )

    def get_assigned_tickets(self) -> list[Ticket]:
        """List all non-Done tickets assigned to the authenticated user."""
        issues = self._jira.search_issues(
            "assignee = currentUser() AND status != Done",
            maxResults=50,
        )
        return [
            Ticket(
                key=issue.key,
                summary=issue.fields.summary,
                description=issue.fields.description,
                acceptance_criteria=getattr(issue.fields, "customfield_10035", None),
                labels=list(issue.fields.labels),
            )
            for issue in issues
        ]

    def transition_ticket(self, ticket_key: str, target_status: str) -> None:
        """Move a ticket to a new status (e.g. 'In Progress', 'In Review').

        Looks up available transitions by name.  If the target status isn't
        found, logs a warning and does nothing.
        """
        issue = self._jira.issue(ticket_key)
        transitions = self._jira.transitions(issue)
        for t in transitions:
            if t["name"] == target_status:
                self._jira.transition_issue(issue, t["id"])
                logger.info("Transitioned %s to '%s'", ticket_key, target_status)
                return
        logger.warning(
            "Transition '%s' not found for %s. Available: %s",
            target_status,
            ticket_key,
            [t["name"] for t in transitions],
        )
