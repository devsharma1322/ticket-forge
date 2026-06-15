# ticket-forge — Setup Guide

A step-by-step guide to get ticket-forge running locally. For architecture and usage details, see [README.md](README.md).

---

## 1. Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.11+ | Required — pinned in `pyproject.toml` |
| `git` | any recent | Must be on `PATH`; used to clone the target repo |
| Google Gemini API key | — | **Free tier available** via [Google AI Studio](https://aistudio.google.com/apikey) |
| GitHub account | — | Free; needs a personal access token |
| Jira Cloud account | — | Free tier (≤10 users) works fine |

---

## 2. Get the code

```bash
git clone https://github.com/<your-user>/ticket-forge.git
cd ticket-forge
```

---

## 3. Create a virtual environment and install

```bash
python3 -m venv .venv
source .venv/bin/activate          # macOS / Linux
# .venv\Scripts\activate           # Windows PowerShell

pip install -e ".[dev]"
```

Verify the CLI is on your `PATH`:

```bash
ticket-forge --help
```

You should see four commands: `list-tickets`, `run`, `fix-comments`, `serve`.

---

## 4. Collect your credentials

### 4a. Google Gemini API key
1. Go to <https://aistudio.google.com/apikey>
2. Sign in with a Google account → **Create API key**
3. Copy the key (starts with `AIza...`)
4. The free tier is sufficient for low-volume usage; see [pricing](https://ai.google.dev/pricing) for paid quotas

### 4b. GitHub personal access token
1. Go to <https://github.com/settings/tokens>
2. **Generate new token (classic)**
3. Scopes needed: `repo` (full control of private repositories)
4. Copy the `ghp_...` value

### 4c. Jira API token
1. Go to <https://id.atlassian.com/manage-profile/security/api-tokens>
2. **Create API token** → give it a label (e.g. `ticket-forge`)
3. Copy the token immediately (it's only shown once)
4. Note your Jira URL (e.g. `https://your-org.atlassian.net`) and the email on your Atlassian account

### 4d. Target repo URL
The HTTPS clone URL of the repo where ticket-forge should commit code, e.g. `https://github.com/your-org/your-app.git`. Your GitHub token must have push access to this repo.

---

## 5. Configure `.env`

```bash
cp .env.example .env
```

Open `.env` and fill in:

```ini
# Required
GEMINI_API_KEY=AIza...
GITHUB_TOKEN=ghp_...
JIRA_URL=https://your-org.atlassian.net
JIRA_EMAIL=you@example.com
JIRA_API_TOKEN=your-jira-token
TARGET_REPO_URL=https://github.com/your-org/your-app.git

# Optional — defaults shown
TARGET_REPO_DEFAULT_BRANCH=main
TARGET_REPO_LOCAL_PATH=/tmp/ticket-forge/repo
GEMINI_MODEL=gemini-2.5-flash
MAX_EDIT_RETRIES=3
MAX_FILES_PER_TICKET=20

# Optional — enable validation gates inside the retry loop
TEST_COMMAND=pytest
LINT_COMMAND=ruff check .

# Optional — only needed if you run the webhook server
GITHUB_WEBHOOK_SECRET=some-random-string
```

> **Tip:** Setting `TEST_COMMAND` and `LINT_COMMAND` is highly recommended — the ReviewerAgent runs them after each edit attempt and feeds failures back to Gemini for the next retry (up to `MAX_EDIT_RETRIES`).

---

## 6. Verify the install works

Run the project's own checks — these don't need any API keys (tests are fully mocked):

```bash
ruff check src/ tests/
mypy src/ticket_forge/ --ignore-missing-imports
pytest tests/ -v
```

All three should pass.

Then verify your credentials by listing your Jira tickets (the first command that actually hits external services):

```bash
ticket-forge list-tickets
```

If you see your assigned tickets, you're set.

---

## 7. First run

Pick a small ticket and try a dry run (applies edits locally but skips commit/push/PR):

```bash
ticket-forge run PROJ-123 --dry-run
```

Inspect the changes in `TARGET_REPO_LOCAL_PATH` (default `/tmp/ticket-forge/repo`). If they look right, run for real:

```bash
ticket-forge run PROJ-123
```

This will:
1. Transition the Jira ticket to **In Progress**
2. Branch `ticket-forge/PROJ-123` off `main`
3. Plan → generate → apply edits (with up to `MAX_EDIT_RETRIES` validation rounds)
4. Push the branch and open a GitHub PR
5. Transition the Jira ticket to **In Review**

---

## 8. (Optional) Webhook server

If you want `/fix` comments on PRs and auto-triggered Jira runs:

```bash
ticket-forge serve --port 8000
```

Then configure webhooks per the [README's Webhook Setup section](README.md#webhook-setup). Make sure `GITHUB_WEBHOOK_SECRET` matches the secret you set in GitHub.

---

## 9. (Optional) Docker

```bash
docker build -t ticket-forge .
docker run --env-file .env ticket-forge run PROJ-123
docker run --env-file .env -p 8000:8000 ticket-forge          # webhook mode
```

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `ticket-forge: command not found` | venv not active | `source .venv/bin/activate` |
| `GEMINI_API_KEY` validation error | `.env` not in repo root, or key missing | Check `cp .env.example .env` ran in the repo root |
| `401 Unauthorized` from Jira | Wrong email or token | Email must match the Atlassian account that owns the token |
| `403` on `git push` | Token lacks `repo` scope, or no push access | Regenerate token with `repo` scope; verify you can push manually |
| Gemini returns non-JSON / parse errors | Model deviated from contract (rare) | Re-run; if persistent, try a different `GEMINI_MODEL` (e.g. `gemini-2.5-pro`) |
| `RESOURCE_EXHAUSTED` from Gemini | Free-tier per-minute quota hit | Wait a minute and retry, or upgrade to a paid tier |
| Tests fail after edits (retry exhausted) | Real bug in generated code | Inspect the working tree at `TARGET_REPO_LOCAL_PATH`, then either re-run or fix manually |
| Webhook returns `401` | `GITHUB_WEBHOOK_SECRET` mismatch | Make sure the secret in GitHub == the secret in `.env` |

---

## Next steps

- Read [README.md](README.md) for architecture, agent design, and CLI reference.
- Read [CLAUDE.md](CLAUDE.md) for contributor guidance and extension points.
