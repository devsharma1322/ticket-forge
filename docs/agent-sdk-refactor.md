# Refactor sketch: `CoderAgent` → agentic tool-use loop

**Status:** design sketch, not yet implemented.
**Goal:** replace `CoderAgent`'s single-shot, full-file-rewrite JSON prompting with a
tool-using agent loop, while keeping the existing Jira/GitHub/webhook orchestration
untouched.

## Why

Today `CoderAgent` makes **one** `messages.create()` call per step and asks Claude to
return the *entire* updated content of every file as a JSON array (`generate_edits`,
`fix_review_comments`). That design has three structural weaknesses:

1. **No exploration.** Claude only sees the files the separate `plan()` step guessed it
   would need. It can't open a file it didn't pre-list, follow an import, or grep.
2. **Full-file rewrites.** Returning whole files is token-heavy and error-prone — a
   single mismatched brace in a large file is a silent regression.
3. **Brittle recovery.** Lint/test failures are handled by an *external* retry loop
   (`Orchestrator` → `generate_edits(previous_failure=...)`), which re-runs the whole
   single-shot prompt instead of letting the model reason over the error in place.

An agentic loop fixes all three: the model reads, greps, makes targeted edits, runs the
tests itself, sees the failure, and iterates — all within one turn-taking session.

## What changes / what stays

| Component | Change |
|---|---|
| `Orchestrator.run_ticket` | Collapses `plan → read_files → generate_edits → apply → validate` **retry loop** into a single `coder.implement(ticket)` call. Still does clone, branch, commit, push, PR, Jira transitions. |
| `CoderAgent` | Rewritten around `client.beta.messages.tool_runner` with custom tools backed by `RepoManager` + `ReviewerAgent`. `plan()` disappears (the model plans implicitly). |
| `RepoManager` | Unchanged — its `read_files` / `apply_edits` / `run_command` become the tool bodies. |
| `ReviewerAgent.validate` | Still the lint/test gate, but now exposed to the model **as a `run_checks` tool** so it self-corrects in-loop, *and* re-run once by the orchestrator as the final gate before commit. |
| `GitHubClient` / `JiraClient` / `webhooks.py` | Unchanged. |
| `models/schemas.py` `FileEdit` | Still used by `apply_edits`; the agent produces edits via the `edit_file`/`write_file` tools rather than a parsed JSON array. |

## Dependency + model bumps

- `pyproject.toml`: bump the floor to a version with the tool runner, e.g.
  `anthropic>=0.69,<1` (0.96 is already installed in `.venv`).
- `CLAUDE_MODEL` default: move from the deprecated `claude-sonnet-4-20250514` to
  **`claude-opus-4-8`** — for an agentic coding loop, run at `effort: "xhigh"` (Claude
  Code's default for coding) with adaptive thinking. Sonnet 4.6 is the cost-conscious
  fallback.

## Sketch — `agents/coder.py`

```python
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import anthropic
from anthropic import beta_tool

from ticket_forge.models.schemas import FileEdit

if TYPE_CHECKING:
    from ticket_forge.agents.reviewer import ReviewerAgent
    from ticket_forge.config import Settings
    from ticket_forge.models.schemas import Ticket
    from ticket_forge.repo_manager import RepoManager

logger = logging.getLogger(__name__)


class CoderAgent:
    """Drives a tool-using Claude loop to implement a ticket in a cloned repo."""

    def __init__(self, settings: Settings, repo: RepoManager, reviewer: ReviewerAgent) -> None:
        self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        self._model = settings.claude_model          # claude-opus-4-8
        self._max_files = settings.max_files_per_ticket
        self._repo = repo
        self._reviewer = reviewer

    def implement(self, ticket: Ticket, extra_context: str = "") -> list[str]:
        """Run the agent until it finishes. Returns the list of touched paths.

        The single entry point for BOTH flows:
        - run_ticket  → extra_context = ""
        - fix_comments → extra_context = the rendered review comments
        """
        repo, reviewer = self._repo, self._reviewer
        edited: set[str] = set()

        @beta_tool
        def list_files(pattern: str = "**/*") -> str:
            """List repository files matching a glob pattern (repo-relative)."""
            return repo.get_file_tree()  # or a glob-backed variant

        @beta_tool
        def read_file(path: str) -> str:
            """Read one repository file. Args: path — repo-relative path."""
            return repo.read_files([path]).get(path, f"ERROR: {path!r} not found")

        @beta_tool
        def edit_file(path: str, old: str, new: str) -> str:
            """Replace the FIRST exact occurrence of `old` with `new` in `path`.
            Prefer this over write_file for changes to existing files."""
            if path not in edited and len(edited) >= self._max_files:
                return f"ERROR: edit budget ({self._max_files} files) exhausted."
            current = repo.read_files([path]).get(path, "")
            if old not in current:
                return "ERROR: `old` text not found — re-read the file and retry."
            repo.apply_edits([FileEdit(path=path, original=current,
                                       updated=current.replace(old, new, 1))])
            edited.add(path)
            return f"OK: edited {path}"

        @beta_tool
        def write_file(path: str, content: str) -> str:
            """Create or overwrite `path` with full `content` (use for new files)."""
            if path not in edited and len(edited) >= self._max_files:
                return f"ERROR: edit budget ({self._max_files} files) exhausted."
            repo.apply_edits([FileEdit(path=path, original=None, updated=content)])
            edited.add(path)
            return f"OK: wrote {path}"

        @beta_tool
        def run_checks() -> str:
            """Run lint + tests against the working tree. Call before finishing.
            Returns the failure output so you can fix it, or 'PASS'."""
            ok, output = reviewer.validate([FileEdit(path=p, original=None, updated="")
                                            for p in edited], repo)
            return "PASS" if ok else output

        runner = self._client.beta.messages.tool_runner(
            model=self._model,
            max_tokens=16000,
            system=self._system_prompt(),
            tools=[list_files, read_file, edit_file, write_file, run_checks],
            messages=[{"role": "user", "content": self._brief(ticket, extra_context)}],
            # output_config={"effort": "xhigh"}, thinking={"type": "adaptive"}
        )
        for message in runner:                       # SDK drives the loop
            logger.info("coder turn: stop_reason=%s", message.stop_reason)

        return sorted(edited)

    def _system_prompt(self) -> str:
        return (
            "You are a senior engineer working in a cloned git repo. Explore with "
            "list_files/read_file, make targeted edits with edit_file (write_file only "
            "for new files), then call run_checks and fix any failures before you stop. "
            "Make only the changes the ticket requires."
        )

    def _brief(self, ticket: Ticket, extra_context: str) -> str:
        parts = [f"Ticket {ticket.key}: {ticket.summary}",
                 ticket.description or "",
                 f"Acceptance criteria:\n{ticket.acceptance_criteria or 'N/A'}"]
        if extra_context:
            parts.append(f"\nAddress these review comments:\n{extra_context}")
        return "\n\n".join(p for p in parts if p)
```

### Orchestrator after the change (pseudo-diff)

```python
# run_ticket: replaces plan + read_files + the generate/apply/validate retry loop
coder = CoderAgent(settings, repo, reviewer)
touched = coder.implement(ticket)
ok, output = reviewer.validate([...], repo)   # final external gate (belt & suspenders)
if not ok:
    raise RuntimeError(f"checks still failing after agent loop:\n{output}")
repo.commit_and_push(f"{ticket.key}: {ticket.summary}", branch)
# ... create_pr, transition Jira — unchanged

# fix_comments: same call, different context
coder.implement(ticket, extra_context=render_comments(comments))
```

## Why the tool runner (manual loop alternative)

`tool_runner` handles the call→execute→feed-back loop for us. Drop to the **manual loop**
(`while True: messages.create(...); if stop_reason == "end_turn": break; ...`) only if we
want human-in-the-loop approval before each edit, or per-tool audit logging — both
plausible for an autonomous PR bot, so this is a likely follow-up.

## Why not Managed Agents

Managed Agents would have Anthropic host the container, clone the repo
(`github_repository` resource), and run the loop server-side — attractive, but it
**replaces** `RepoManager`, the local clone, and the webhook server, and PR creation
then needs the GitHub MCP server + a credential vault. That's a bigger rewrite than
swapping the brain. Worth revisiting if we ever want to drop the self-hosted runtime.

## Testing impact

- `tests/test_coder.py`: the three single-shot tests are replaced by tests that mock
  `tool_runner` to emit a scripted sequence of tool calls and assert the right
  `RepoManager` methods fire (and that the `max_files` budget is enforced in `edit_file`).
- `tests/test_orchestrator.py`: `CoderAgent` is now constructed with `(settings, repo,
  reviewer)` and exposes `implement()` instead of `plan()/generate_edits()` — update the
  mocks accordingly.
- Keep the "all external calls mocked" rule from `CLAUDE.md`.

## Rollout

1. Bump `anthropic` floor + default model; land as its own commit.
2. Add the tool-backed `CoderAgent` behind a `settings.use_agent_loop` flag.
3. Port `run_ticket`, then `fix_comments`.
4. Delete the old `plan`/`generate_edits`/`fix_review_comments` path once the flag is on
   by default.
```
