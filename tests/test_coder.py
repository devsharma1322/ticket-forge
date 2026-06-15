from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from ticket_forge.agents.coder import CoderAgent
from ticket_forge.models.schemas import Ticket


def _text_response(text: str) -> MagicMock:
    """Build a mock Gemini response whose ``.text`` returns canned JSON."""
    mock_response = MagicMock()
    mock_response.text = text
    return mock_response


class TestCoderAgent:
    def setup_method(self) -> None:
        self.settings = MagicMock()
        self.settings.gemini_api_key = "test-key"
        self.settings.gemini_model = "gemini-2.5-flash"
        self.settings.max_files_per_ticket = 20

    @patch("ticket_forge.agents.coder.genai.Client")
    def test_plan_returns_structured_data(self, mock_client_cls: MagicMock) -> None:
        plan_response = json.dumps(
            {
                "plan": "Add login endpoint to auth module",
                "files_to_read": ["src/app.py", "src/auth/__init__.py"],
                "files_to_create": ["src/auth/login.py"],
                "files_to_edit": ["src/app.py"],
            }
        )

        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.return_value = _text_response(plan_response)

        agent = CoderAgent(self.settings)
        ticket = Ticket(key="PROJ-1", summary="Add login", description="Add login endpoint")

        result = agent.plan(ticket, "src/\n  app.py\n  auth/\n    __init__.py")

        assert result["plan"] == "Add login endpoint to auth module"
        assert "src/app.py" in result["files_to_read"]
        assert "src/auth/login.py" in result["files_to_create"]
        # Sanity: the call asked for JSON mime-type so Gemini returns parseable output.
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        assert call_kwargs["model"] == "gemini-2.5-flash"
        assert call_kwargs["config"].response_mime_type == "application/json"

    @patch("ticket_forge.agents.coder.genai.Client")
    def test_generate_edits_returns_file_edits(self, mock_client_cls: MagicMock) -> None:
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
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.return_value = _text_response(edits_response)

        agent = CoderAgent(self.settings)
        ticket = Ticket(key="PROJ-1", summary="Add login", description="Add login endpoint")
        plan_data = {"plan": "Add login endpoint", "files_to_read": [], "files_to_edit": []}

        edits = agent.generate_edits(ticket, plan_data, {"src/app.py": "app = Flask(__name__)"})

        assert len(edits) == 1
        assert edits[0].path == "src/auth/login.py"
        assert "def login" in edits[0].updated

    @patch("ticket_forge.agents.coder.genai.Client")
    def test_generate_edits_respects_max_files(self, mock_client_cls: MagicMock) -> None:
        self.settings.max_files_per_ticket = 1

        edits_response = json.dumps(
            [
                {"path": "file1.py", "original": None, "updated": "content1"},
                {"path": "file2.py", "original": None, "updated": "content2"},
            ]
        )

        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        mock_client.models.generate_content.return_value = _text_response(edits_response)

        agent = CoderAgent(self.settings)
        ticket = Ticket(key="PROJ-1", summary="Test", description="Test")

        edits = agent.generate_edits(ticket, {"plan": "test"}, {})

        assert len(edits) == 1

    def test_strip_json_fences(self) -> None:
        assert CoderAgent._strip_json_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
        assert CoderAgent._strip_json_fences('```\n[1,2]\n```') == "[1,2]"
        assert CoderAgent._strip_json_fences('{"a": 1}') == '{"a": 1}'
