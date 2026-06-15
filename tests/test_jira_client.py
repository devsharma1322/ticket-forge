from __future__ import annotations

from unittest.mock import MagicMock, patch

from ticket_forge.clients.jira_client import JiraClient


class TestJiraClient:
    def setup_method(self) -> None:
        self.settings = MagicMock()
        self.settings.jira_url = "https://test.atlassian.net"
        self.settings.jira_email = "test@example.com"
        self.settings.jira_api_token = "test-token"

    @patch("ticket_forge.clients.jira_client.JIRA")
    def test_get_ticket(self, mock_jira_cls: MagicMock) -> None:
        mock_jira = MagicMock()
        mock_jira_cls.return_value = mock_jira

        mock_issue = MagicMock()
        mock_issue.key = "PROJ-42"
        mock_issue.fields.summary = "Add auth endpoint"
        mock_issue.fields.description = "Implement login"
        mock_issue.fields.labels = ["backend"]
        # No custom field
        type(mock_issue.fields).customfield_10035 = None
        mock_jira.issue.return_value = mock_issue

        client = JiraClient(self.settings)
        ticket = client.get_ticket("PROJ-42")

        assert ticket.key == "PROJ-42"
        assert ticket.summary == "Add auth endpoint"
        assert "backend" in ticket.labels
        mock_jira.issue.assert_called_once_with("PROJ-42")

    @patch("ticket_forge.clients.jira_client.JIRA")
    def test_get_assigned_tickets(self, mock_jira_cls: MagicMock) -> None:
        mock_jira = MagicMock()
        mock_jira_cls.return_value = mock_jira

        issue1 = MagicMock()
        issue1.key = "PROJ-1"
        issue1.fields.summary = "Task 1"
        issue1.fields.description = "Desc 1"
        issue1.fields.labels = []
        issue1.fields.customfield_10035 = None

        issue2 = MagicMock()
        issue2.key = "PROJ-2"
        issue2.fields.summary = "Task 2"
        issue2.fields.description = "Desc 2"
        issue2.fields.labels = ["urgent"]
        issue2.fields.customfield_10035 = None

        mock_jira.search_issues.return_value = [issue1, issue2]

        client = JiraClient(self.settings)
        tickets = client.get_assigned_tickets()

        assert len(tickets) == 2
        assert tickets[0].key == "PROJ-1"
        assert tickets[1].labels == ["urgent"]

    @patch("ticket_forge.clients.jira_client.JIRA")
    def test_transition_ticket(self, mock_jira_cls: MagicMock) -> None:
        mock_jira = MagicMock()
        mock_jira_cls.return_value = mock_jira

        mock_issue = MagicMock()
        mock_jira.issue.return_value = mock_issue
        mock_jira.transitions.return_value = [
            {"id": "21", "name": "In Progress"},
            {"id": "31", "name": "Done"},
        ]

        client = JiraClient(self.settings)
        client.transition_ticket("PROJ-42", "In Progress")

        mock_jira.transition_issue.assert_called_once_with(mock_issue, "21")

    @patch("ticket_forge.clients.jira_client.JIRA")
    def test_transition_ticket_not_found(self, mock_jira_cls: MagicMock) -> None:
        mock_jira = MagicMock()
        mock_jira_cls.return_value = mock_jira

        mock_issue = MagicMock()
        mock_jira.issue.return_value = mock_issue
        mock_jira.transitions.return_value = [{"id": "21", "name": "In Progress"}]

        client = JiraClient(self.settings)
        client.transition_ticket("PROJ-42", "Nonexistent")

        mock_jira.transition_issue.assert_not_called()
