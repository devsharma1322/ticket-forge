# ticket-forge

Agentic AI that fetches Jira tickets, generates code with Google Gemini, raises GitHub PRs, and addresses review comments — all automatically.

## How It Works

ticket-forge is an autonomous coding agent. You point it at a Jira ticket, and it:

1. Reads the ticket details (summary, description, acceptance criteria)
2. Clones your target repository and scans its file tree
3. Uses Gemini to **plan** which files to create/edit
4. Uses Gemini to **generate** the actual code changes
5. Applies the edits, commits, pushes, and opens a GitHub Pull Request
6. Updates the Jira ticket status throughout the process

It can also **fix PR review comments** automatically — either via a CLI command or by commenting `/fix` on the PR.

## Architecture

```
┌──────────┐     ┌──────────────┐     ┌───────────┐
│   Jira   │────▶│              │────▶│  GitHub   │
│  Tickets │     │ ticket-forge │     │    PR     │
└──────────┘     │              │     └───────────┘
                 │  Gemini AI   │           │
┌──────────┐     │   (Google)   │     ┌─────▼─────┐
│  CLI /   │────▶│              │◀────│  Review   │
│ Webhooks │     └──────────────┘     │ Comments  │
└──────────┘                          └───────────┘
```

### Flow 1 — Ticket → PR

```
ticket-forge run PROJ-123
```

1. **Fetch** — Retrieves the Jira ticket and transitions it to "In Progress"
2. **Clone** — Clones (or pulls) the target repo, creates a feature branch `ticket-forge/PROJ-123`
3. **Plan** — The CoderAgent sends the ticket + file tree to Gemini, which returns a structured plan (files to read, create, edit)
4. **Generate** — The CoderAgent sends the plan + relevant file contents to Gemini, which returns the actual code edits as JSON
5. **Apply** — Edits are written to disk via the RepoManager
6. **Push** — Changes are committed and pushed to the feature branch
7. **PR** — A GitHub draft PR is opened with the ticket link and plan summary
8. **Transition** — The Jira ticket is moved to "In Review"

### Flow 2 — Fix PR Comments

```
ticket-forge fix-comments 42
```

1. **Fetch comments** — Reads all review comments from the GitHub PR
2. **Generate fixes** — The CoderAgent sends the comments + current file contents to Gemini
3. **Apply & push** — Fixes are applied, committed, and pushed
4. **Reply** — Each review comment thread gets an automated reply ("Fixed in latest push.")

## Agents

ticket-forge uses two agents that work together inside the Orchestrator:

### CoderAgent (`agents/coder.py`)

The **CoderAgent** is the brain — it talks to the Google Gemini API (via the `google-genai` SDK) to generate code. It has three capabilities:

| Method | What it does | When it's called |
|---|---|---|
| `plan()` | Sends the Jira ticket + repo file tree to Gemini. Returns a JSON plan with which files to read, create, and edit. | At the start of `run_ticket` |
| `generate_edits()` | Sends the plan + actual file contents to Gemini. Returns a list of `FileEdit` objects (path + updated content). Respects `max_files_per_ticket` to prevent runaway edits. | After planning |
| `fix_review_comments()` | Sends PR review comments + current files to Gemini. Returns edits that address each comment. | During `fix_comments` |

**How Gemini communication works:**
- Each method constructs a detailed prompt with all relevant context (ticket info, file tree, file contents, review comments)
- Every call is made with `response_mime_type="application/json"` so Gemini's response is guaranteed-parseable JSON
- The `_strip_json_fences()` helper defensively removes any accidental ` ```json ``` ` wrappers
- Responses are parsed into Pydantic models (`FileEdit`) for type-safe downstream use

### ReviewerAgent (`agents/reviewer.py`)

The **ReviewerAgent** is a validation layer. It checks whether the generated edits are sane before they get committed. Currently it performs a basic check (are there edits at all?), but it's designed to be extended with:

- Running test commands (`TEST_COMMAND` env var)
- Running lint commands (`LINT_COMMAND` env var)
- Static analysis on the generated code

The agent reads `test_command` and `lint_command` from settings, making it easy to plug in project-specific validation without changing code.

### How They Work Together

```
Orchestrator
  ├── JiraClient.get_ticket()          # Fetch ticket details
  ├── RepoManager.clone_or_pull()      # Get the code
  ├── CoderAgent.plan()                # Ask Gemini: "what should we change?"
  ├── RepoManager.read_files()         # Read the files Gemini wants to see
  ├── CoderAgent.generate_edits()      # Ask Gemini: "write the code"
  ├── RepoManager.apply_edits()        # Write files to disk
  ├── ReviewerAgent.validate()         # Sanity-check the edits
  ├── RepoManager.commit_and_push()    # Git commit + push
  ├── GitHubClient.create_pr()         # Open the draft PR
  └── JiraClient.transition_ticket()   # Move ticket to "In Review"
```

## Project Structure

```
src/ticket_forge/
├── __init__.py              # Package marker
├── config.py                # Settings loaded from .env via pydantic-settings
├── cli.py                   # Typer CLI — the main entry point (list-tickets, run, fix-comments, serve)
├── orchestrator.py          # Orchestrator — coordinates the full ticket→PR and fix-comments flows
├── repo_manager.py          # Git operations — clone, branch, read files, apply edits, commit, push
├── webhooks.py              # FastAPI webhook server for GitHub (/fix) and Jira (auto-assign) events
├── models/
│   └── schemas.py           # Pydantic models — Ticket, FileEdit, ReviewComment
├── clients/
│   ├── jira_client.py       # Jira API wrapper — fetch tickets, list assigned, transition status
│   └── github_client.py     # GitHub API wrapper — create PRs, read/reply to review comments
└── agents/
    ├── coder.py             # CoderAgent — Gemini-powered planning, code generation, and comment fixing
    └── reviewer.py          # ReviewerAgent — validates generated edits before commit
```

## Prerequisites & Costs

| Service | Purpose | Cost |
|---|---|---|
| **Google Gemini API** | AI code generation & planning | **Free tier** available via Google AI Studio; paid tier for higher quotas ([pricing](https://ai.google.dev/pricing)) |
| **Jira Cloud** | Ticket management & transitions | Free tier available (up to 10 users) |
| **GitHub** | PR creation, review comments | Free for public repos; free tier for private repos |

> **Note:** Gemini has a generous free tier on Google AI Studio, so you can run ticket-forge end-to-end without any paid services for low-volume usage.

## Quick Start

### 1. Install

```bash
# Create a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install from source (with dev dependencies for testing)
pip install -e ".[dev]"

# Or with Docker
docker build -t ticket-forge .
```

### 2. Configure

Copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
```

Required environment variables:

| Variable | Description | Where to get it |
|---|---|---|
| `GEMINI_API_KEY` | Google AI Studio API key for Gemini | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) — **free tier available** |
| `GITHUB_TOKEN` | GitHub Personal Access Token | [github.com/settings/tokens](https://github.com/settings/tokens) — free |
| `JIRA_URL` | Jira instance URL (e.g. `https://your-instance.atlassian.net`) | Your Jira instance — free tier available (up to 10 users) |
| `JIRA_EMAIL` | Jira account email | Your Jira account — free |
| `JIRA_API_TOKEN` | Jira API token | [id.atlassian.com/manage-profile/security/api-tokens](https://id.atlassian.com/manage-profile/security/api-tokens) — free |
| `TARGET_REPO_URL` | HTTPS clone URL of the target repo | Your GitHub repo URL — free |

Optional configuration:

| Variable | Default | Description |
|---|---|---|
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model to use (e.g. `gemini-2.5-flash`, `gemini-2.5-pro`) |
| `TARGET_REPO_DEFAULT_BRANCH` | `main` | Base branch for PRs |
| `TARGET_REPO_LOCAL_PATH` | `/tmp/ticket-forge/repo` | Local path to clone the repo |
| `MAX_EDIT_RETRIES` | `3` | Max retry attempts when tests fail |
| `MAX_FILES_PER_TICKET` | `20` | Max files Gemini can edit per ticket |
| `TEST_COMMAND` | *(empty)* | Command to run tests after edits (e.g. `pytest`) |
| `LINT_COMMAND` | *(empty)* | Command to run linter after edits (e.g. `ruff check .`) |
| `GITHUB_WEBHOOK_SECRET` | *(empty)* | Secret for verifying GitHub webhook signatures |

### 3. Use

```bash
# List your assigned Jira tickets
ticket-forge list-tickets

# Run a ticket end-to-end (generates code + opens PR)
ticket-forge run PROJ-123

# Dry run (shows the plan without pushing or creating a PR)
ticket-forge run PROJ-123 --dry-run

# Fix PR review comments
ticket-forge fix-comments 42

# Start the webhook server (for automated triggers)
ticket-forge serve --port 8000
```

### 4. Run Tests

```bash
# Run the full test suite (all tests use mocks — no API keys needed)
pytest -v
```

## Webhook Setup

### GitHub Webhook
1. Go to your repo → Settings → Webhooks → Add webhook
2. Payload URL: `https://your-server/webhooks/github`
3. Content type: `application/json`
4. Secret: set `GITHUB_WEBHOOK_SECRET` in your `.env`
5. Events: select "Issue comments"

When someone comments `/fix` on a PR, ticket-forge will automatically fetch the review comments, generate fixes with Gemini, and push them.

### Jira Webhook
1. Go to Jira → Settings → System → WebHooks
2. URL: `https://your-server/webhooks/jira`
3. Events: Issue updated
4. JQL filter (optional): `project = PROJ AND assignee = currentUser()`

When a ticket is assigned, ticket-forge will automatically start working on it.

## Docker

```bash
# Build
docker build -t ticket-forge .

# Run a ticket
docker run --env-file .env ticket-forge run PROJ-123

# Start webhook server
docker run --env-file .env -p 8000:8000 ticket-forge
```

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Lint
ruff check src/ tests/

# Type check
mypy src/ticket_forge/ --ignore-missing-imports

# Test
pytest tests/ -v
```

## License

MIT
