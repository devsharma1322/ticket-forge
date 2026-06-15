from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from anthropic.types import TextBlock

from ticket_forge.agents.coder import CoderAgent
from ticket_forge.models.schemas import Ticket


def _text_response(text: str) -> MagicMock:
    """Build a mock Claude response whose content is a real TextBlock.

    Using an actual TextBlock (not a bare MagicMock) keeps the mock faithful
    to the SDK's response shape, so CoderAgent._extract_text narrows correctly.
    """
    mock_msg = MagicMock()
    mock_msg.content = [TextBlock(type="text", text=text, citations=None)]
    return mock_msg


class TestCoderAgent:
    def setup_method(self) -> None:
        self.settings = MagicMock()
        self.settings.anthropic_api_key = "test-key"
        self.settings.claude_model = "claude-sonnet-4-20250514"
        self.settings.max_files_per_ticket = 20

    @patch("ticket_forge.agents.coder.anthropic.Anthropic")
    def test_plan_returns_structured_data(self, mock_anthropic_cls: MagicMock) -> None:
        plan_response = json.dumps(
            {
                "plan": "Add login endpoint to auth module",
                "files_to_read": ["src/app.py", "src/auth/__init__.py"],
                "files_to_create": ["src/auth/login.py"],
                "files_to_edit": ["src/app.py"],
            }
        )

        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = _text_response(plan_response)

        agent = CoderAgent(self.settings)
        ticket = Ticket(key="PROJ-1", summary="Add login", description="Add login endpoint")

        result = agent.plan(ticket, "src/\n  app.py\n  auth/\n    __init__.py")

        assert result["plan"] == "Add login endpoint to auth module"
        assert "src/app.py" in result["files_to_read"]
        assert "src/auth/login.py" in result["files_to_create"]

    @patch("ticket_forge.agents.coder.anthropic.Anthropic")
    def test_generate_edits_returns_file_edits(self, mock_anthropic_cls: MagicMock) -> None:
        edits_response = json.dumps(
            [
                {
                    "path": "src/auth/login.py",
                    "original": None,
                    "updated": "def login(email, password):\n    return {'token': 'jwt'}",
                }
            ]
        )

        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = _text_response(edits_response)

        agent = CoderAgent(self.settings)
        ticket = Ticket(key="PROJ-1", summary="Add login", description="Add login endpoint")
        plan_data = {"plan": "Add login endpoint", "files_to_read": [], "files_to_edit": []}

        edits = agent.generate_edits(ticket, plan_data, {"src/app.py": "app = Flask(__name__)"})

        assert len(edits) == 1
        assert edits[0].path == "src/auth/login.py"
        assert "def login" in edits[0].updated

    @patch("ticket_forge.agents.coder.anthropic.Anthropic")
    def test_generate_edits_respects_max_files(self, mock_anthropic_cls: MagicMock) -> None:
        self.settings.max_files_per_ticket = 1

        edits_response = json.dumps(
            [
                {"path": "file1.py", "original": None, "updated": "content1"},
                {"path": "file2.py", "original": None, "updated": "content2"},
            ]
        )

        mock_client = MagicMock()
        mock_anthropic_cls.return_value = mock_client
        mock_client.messages.create.return_value = _text_response(edits_response)

        agent = CoderAgent(self.settings)
        ticket = Ticket(key="PROJ-1", summary="Test", description="Test")

        edits = agent.generate_edits(ticket, {"plan": "test"}, {})

        assert len(edits) == 1

    def test_strip_json_fences(self) -> None:
        assert CoderAgent._strip_json_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
        assert CoderAgent._strip_json_fences('```\n[1,2]\n```') == "[1,2]"
        assert CoderAgent._strip_json_fences('{"a": 1}') == '{"a": 1}'
