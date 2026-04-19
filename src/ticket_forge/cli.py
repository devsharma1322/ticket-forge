from __future__ import annotations

import logging
import sys

import typer

from ticket_forge.config import get_settings

app = typer.Typer(
    name="ticket-forge",
    help="Agentic AI: Jira ticket → code → GitHub PR, powered by Claude.",
    no_args_is_help=True,
)


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )


@app.command()
def run(
    ticket_key: str = typer.Argument(..., help="Jira ticket key, e.g. PROJ-123"),
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="Show plan without pushing"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Fetch a Jira ticket, generate code with Claude, and open a PR."""
    _setup_logging(verbose)
    settings = get_settings()
    from ticket_forge.orchestrator import Orchestrator

    orch = Orchestrator(settings)
    url = orch.run_ticket(ticket_key, dry_run=dry_run)
    if url:
        typer.echo(f"PR created: {url}")
    elif dry_run:
        typer.echo("Dry run complete — no changes pushed.")


@app.command()
def fix_comments(
    pr_number: int = typer.Argument(..., help="GitHub PR number"),
    dry_run: bool = typer.Option(False, "--dry-run", "-n"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Address review comments on a PR using Claude."""
    _setup_logging(verbose)
    settings = get_settings()
    from ticket_forge.orchestrator import Orchestrator

    orch = Orchestrator(settings)
    count = orch.fix_comments(pr_number, dry_run=dry_run)
    typer.echo(f"Addressed {count} comment(s) on PR #{pr_number}.")


@app.command()
def list_tickets(
    assignee: str | None = typer.Option(None, "--assignee", "-a", help="Jira username"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """List assigned Jira tickets."""
    _setup_logging(verbose)
    settings = get_settings()
    from ticket_forge.clients.jira_client import JiraClient

    client = JiraClient(settings)
    tickets = client.get_assigned_tickets(assignee)
    if not tickets:
        typer.echo("No open tickets found.")
        return
    for t in tickets:
        labels = f" [{', '.join(t.labels)}]" if t.labels else ""
        typer.echo(f"  {t.key:<12} {t.summary}{labels}")


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", "--host"),
    port: int = typer.Option(8000, "--port"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Start the webhook server (FastAPI + uvicorn)."""
    _setup_logging(verbose)
    import uvicorn

    uvicorn.run("ticket_forge.server.webhooks:fastapi_app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
