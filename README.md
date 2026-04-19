# ticket-forge

Agentic AI that fetches Jira tickets, generates code with Claude, raises GitHub PRs, and addresses review comments automatically.

## Architecture

```
┌──────────┐     ┌──────────────┐     ┌───────────┐
│   Jira   │────▶│              │────▶│  GitHub   │
│  Tickets │     │ ticket-forge │     │    PR     │
└──────────┘     │              │     └───────────┘
                 │  Claude AI   │           │
┌──────────┐     │  (Anthropic) │     ┌─────▼─────┐
│  CLI /   │────▶│              │◀────│  Review   │
│ Webhooks │     └──────────────┘     │ Comments  │
└──────────┘                          └───────────┘
```

**Flow 1 — Ticket → PR:**
1. Fetch Jira ticket → transition to "In Progress"
2. Clone target repo, create feature branch
3. Claude plans which files to change
4. Claude generates code edits
5. Apply edits, run tests (retry on failure)
6. Commit, push, open PR
7. Transition Jira to "In Review"

**Flow 2 — Fix PR Comments:**
1. Triggered by `/fix` comment on PR or CLI command
2. Fetch review comments from GitHub
3. Claude reads comments + current code → generates fixes
4. Apply, commit, push, reply to each comment thread

## Quick Start

### 1. Install

```bash
# From source
pip install -e ".[dev]"

# Or with Docker
docker build -t ticket-forge .
```

### 2. Configure

Copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
```

Required variables:
| Variable | Description |
|---|---|
| `ANTHROPIC_API_KEY` | Anthropic API key for Claude |
| `GITHUB_TOKEN` | GitHub Personal Access Token |
| `JIRA_URL` | Jira instance URL (e.g. `https://org.atlassian.net`) |
| `JIRA_EMAIL` | Jira account email |
| `JIRA_API_TOKEN` | Jira API token |
| `TARGET_REPO_URL` | HTTPS clone URL of the target repo |

### 3. Use

```bash
# List your assigned tickets
ticket-forge list-tickets

# Run a ticket (generates code + opens PR)
ticket-forge run PROJ-123

# Dry run (shows plan without pushing)
ticket-forge run PROJ-123 --dry-run

# Fix PR review comments
ticket-forge fix-comments 42

# Start webhook server
ticket-forge serve --port 8000
```

## Webhook Setup

### GitHub Webhook
1. Go to your repo → Settings → Webhooks → Add webhook
2. Payload URL: `https://your-server/webhooks/github`
3. Content type: `application/json`
4. Secret: set `GITHUB_WEBHOOK_SECRET` in your `.env`
5. Events: select "Issue comments"

When someone comments `/fix` on a PR, ticket-forge will automatically address the review comments.

### Jira Webhook
1. Go to Jira → Settings → System → WebHooks
2. URL: `https://your-server/webhooks/jira`
3. Events: Issue updated
4. JQL filter (optional): `project = PROJ AND assignee = your-bot-user`

When a ticket is assigned, ticket-forge will automatically start working on it.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `CLAUDE_MODEL` | `claude-sonnet-4-20250514` | Claude model to use |
| `TARGET_REPO_DEFAULT_BRANCH` | `main` | Base branch for PRs |
| `TARGET_REPO_LOCAL_PATH` | `./workdir/repo` | Local clone path |
| `MAX_EDIT_RETRIES` | `3` | Max test-fix retries |
| `MAX_FILES_PER_TICKET` | `20` | Max files per ticket |
| `TEST_COMMAND` | *(empty)* | e.g. `pytest tests/ -x` |
| `LINT_COMMAND` | *(empty)* | e.g. `ruff check .` |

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
