# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> **Note for the gemini branch:** ticket-forge itself runs on Google Gemini (via the `google-genai` SDK) on this branch — `main` uses Anthropic Claude. The filename `CLAUDE.md` is a Claude Code convention for the assistant reading the repo and is unrelated to which model ticket-forge calls at runtime.

## Commands

Use the `.venv` Python (Python 3.11+ required). Activate with `source .venv/bin/activate` before running anything below.

```bash
pip install -e ".[dev]"                                  # Install with dev deps
pytest tests/ -v                                         # Run all tests (mocked, no API keys needed)
pytest tests/test_coder.py::test_plan_returns_dict -v    # Run a single test
ruff check src/ tests/                                   # Lint
mypy src/ticket_forge/ --ignore-missing-imports          # Type check (configured strict in pyproject)
```

CLI (installed as `ticket-forge` console script):

```bash
ticket-forge list-tickets               # Show your assigned Jira tickets
ticket-forge run PROJ-123               # Ticket → code → PR
ticket-forge run PROJ-123 --dry-run     # Apply edits locally, skip commit/push/PR
ticket-forge fix-comments 42            # Address review comments on PR #42
ticket-forge serve --port 8000          # Start webhook server
```

CI (`.github/workflows/ci.yml`) runs ruff → mypy → pytest in that order; keep all three green.

## Architecture

The system has one coordinator (`Orchestrator`) that drives two flows. Everything else is a thin client or agent it composes.

**`run_ticket()` flow** (`orchestrator.py`):
`JiraClient.get_ticket` → transition to "In Progress" → `RepoManager.clone_or_pull` + `create_branch("ticket-forge/<KEY>")` → `CoderAgent.plan` (Gemini returns JSON: `plan, files_to_read, files_to_create, files_to_edit`) → `RepoManager.read_files` for the listed paths → **retry loop** (up to `max_edit_retries` times): `CoderAgent.generate_edits` → `RepoManager.apply_edits` → `ReviewerAgent.validate` (runs `lint_command` then `test_command`); on failure, the failure output is fed back to `generate_edits` as `previous_failure` for the next attempt. Once validation passes: `commit_and_push` → `GitHubClient.create_pr` (opened as a **draft** by default) → transition Jira to "In Review".

**`fix_comments()` flow**: `GitHubClient.get_pr_comments` → `GitHubClient.get_pr_branch` → `RepoManager.clone_or_pull` + `checkout_branch(<pr branch>)` → read affected files → `CoderAgent.fix_review_comments` → apply, push, then `reply_to_comment` on each thread with "Fixed in latest push."

### Gemini communication contract (`agents/coder.py`)

All three `CoderAgent` methods send a single prompt to `client.models.generate_content` with `response_mime_type="application/json"` and **expect pure JSON back** — no markdown, no prose. `_strip_json_fences()` still runs as a belt-and-suspenders pass to strip stray ```` ```json ```` wrappers before `json.loads`. When changing prompts, preserve this contract (and keep `response_mime_type` set) or the JSON parse will crash. `generate_edits` truncates Gemini's response to `max_files_per_ticket` (default 20) as a runaway-edit safety cap.

### Configuration

`config.py` defines a single pydantic-settings `Settings` class loaded from env or `.env` (see `.env.example`). All components take `Settings` in their constructor — there is no global state. Required: `GEMINI_API_KEY`, `GITHUB_TOKEN`, `JIRA_URL`/`JIRA_EMAIL`/`JIRA_API_TOKEN`, `TARGET_REPO_URL`. CLI commands accept `--repo` and `--jira-url` overrides and will prompt interactively if not set.

### Webhook entry points (`webhooks.py`)

`POST /webhooks/github` — triggers `fix_comments` when a comment body starts with `/fix`. Verifies HMAC-SHA256 signature against `GITHUB_WEBHOOK_SECRET` if set; rejects with 401 if secret is configured but signature missing/invalid.

`POST /webhooks/jira` — triggers `run_ticket` for the issue key in the payload. No signature verification.

### Where to extend

- **Validation hooks**: `ReviewerAgent.validate(edits, repo)` returns `(ok, output)` and runs `lint_command` then `test_command` against the working tree. To add static analysis or other checks, extend `validate()` and return the failure text as the second element so the retry loop can feed it back to Gemini.
- **New agent capabilities**: add a method to `CoderAgent` following the existing prompt-then-`_strip_json_fences`-then-parse pattern; return Pydantic models from `models/schemas.py` rather than raw dicts.

### Tests

`tests/conftest.py` provides `mock_settings` (patches env vars), `sample_ticket`, and `mock_gemini_response`. All tests mock external services — never make real API calls in tests. `pytest-asyncio` is configured in `auto` mode in `pyproject.toml`, so `async def test_*` functions run without an explicit decorator. When mocking `ReviewerAgent`, set `validate.return_value = (True, "")` — the orchestrator unpacks the tuple. When mocking Jira issues for `get_assigned_tickets` / `get_ticket`, explicitly set `issue.fields.customfield_10035 = None` or Pydantic will reject the auto-generated `MagicMock`. To mock Gemini, patch `ticket_forge.agents.coder.genai.Client` and have `client.models.generate_content` return a `MagicMock` whose `.text` is your canned JSON string (see `tests/test_coder.py::_text_response`).
