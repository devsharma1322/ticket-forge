"""CLI entry point for ticket-forge.

Provides four commands:
- `list-tickets` — Show your assigned Jira tickets in a table
- `run PROJ-123` — Generate code for a ticket and open a PR
- `fix-comments 42` — Fix review comments on a GitHub PR
- `serve` — Start the FastAPI webhook server

Installed as the `ticket-forge` console script via pyproject.toml.
"""

from __future__ import annotations

import logging

import typer
from rich.console import Console
from rich.table import Table

from ticket_forge.clients.github_client import DraftPRNotSupportedError
from ticket_forge.config import Settings
from ticket_forge.orchestrator import Orchestrator

app = typer.Typer(name="ticket-forge", help="Agentic AI: Jira tickets → code → GitHub PRs")
console = Console()
logger = logging.getLogger(__name__)


def _get_settings() -> Settings:
    return Settings()


@app.command()
def list_tickets(
    jira_url: str = typer.Option("", "--jira-url", help="Jira instance URL (overrides JIRA_URL)"),
) -> None:
    """List your assigned Jira tickets."""
    settings = _get_settings()
    if jira_url:
        settings.jira_url = jira_url
    if not settings.jira_url:
        settings.jira_url = typer.prompt("Jira instance URL (e.g. https://your-instance.atlassian.net)")
    from ticket_forge.clients.jira_client import JiraClient

    jira = JiraClient(settings)
    tickets = jira.get_assigned_tickets()

    table = Table(title="Assigned Tickets")
    table.add_column("Key", style="cyan")
    table.add_column("Summary")
    table.add_column("Labels", style="green")

    for t in tickets:
        table.add_row(t.key, t.summary, ", ".join(t.labels))

    console.print(table)


@app.command()
def run(
    ticket_key: str = typer.Argument(help="Jira ticket key, e.g. PROJ-123"),
    repo: str = typer.Option("", "--repo", help="Target repo URL (overrides TARGET_REPO_URL)"),
    jira_url: str = typer.Option("", "--jira-url", help="Jira instance URL (overrides JIRA_URL)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show plan without pushing"),
) -> None:
    """Generate code for a Jira ticket and open a PR."""
    settings = _get_settings()
    if jira_url:
        settings.jira_url = jira_url
    if not settings.jira_url:
        settings.jira_url = typer.prompt("Jira instance URL (e.g. https://your-instance.atlassian.net)")
    if repo:
        settings.target_repo_url = repo
    if not settings.target_repo_url:
        settings.target_repo_url = typer.prompt("Target repo URL")
    orch = Orchestrator(settings)

    def _prompt_draft_fallback() -> bool:
        console.print(
            "[yellow]Cannot open a draft PR on this repository.[/yellow] "
            "GitHub rejected the request — draft PRs require a plan that "
            "supports them (free public repos do; private repos need Team/Enterprise)."
        )
        return typer.confirm(
            "Open as a regular (non-draft) PR instead? "
            "[no = leave the branch pushed and skip PR creation]",
            default=True,
        )

    try:
        result = orch.run_ticket(
            ticket_key, dry_run=dry_run, on_draft_unsupported=_prompt_draft_fallback
        )
    except DraftPRNotSupportedError:
        console.print(
            "[yellow]Skipped PR creation.[/yellow] The branch has been pushed; "
            "open a PR manually when ready."
        )
        return
    if result:
        console.print(f"[green]PR created:[/green] {result}")
    else:
        console.print("[yellow]Dry run complete — no PR created.[/yellow]")


@app.command()
def fix_comments(
    pr_number: int = typer.Argument(help="GitHub PR number"),
    repo: str = typer.Option("", "--repo", help="Target repo URL (overrides TARGET_REPO_URL)"),
    jira_url: str = typer.Option("", "--jira-url", help="Jira instance URL (overrides JIRA_URL)"),
) -> None:
    """Fix review comments on a GitHub PR."""
    settings = _get_settings()
    if jira_url:
        settings.jira_url = jira_url
    if not settings.jira_url:
        settings.jira_url = typer.prompt("Jira instance URL (e.g. https://your-instance.atlassian.net)")
    if repo:
        settings.target_repo_url = repo
    if not settings.target_repo_url:
        settings.target_repo_url = typer.prompt("Target repo URL")
    orch = Orchestrator(settings)
    count = orch.fix_comments(pr_number)
    console.print(f"[green]Fixed {count} comment(s).[/green]")


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", help="Host to bind to"),
    port: int = typer.Option(8000, help="Port to listen on"),
) -> None:
    """Start the webhook server."""
    import uvicorn

    from ticket_forge.webhooks import create_app

    web_app = create_app(_get_settings())
    uvicorn.run(web_app, host=host, port=port)


if __name__ == "__main__":
    app()
