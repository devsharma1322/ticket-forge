from __future__ import annotations

import hashlib
import hmac
import logging

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request

from ticket_forge.config import get_settings

logger = logging.getLogger(__name__)

fastapi_app = FastAPI(title="ticket-forge webhooks", version="0.1.0")


def _verify_github_signature(payload: bytes, signature: str, secret: str) -> bool:
    """Verify GitHub webhook X-Hub-Signature-256."""
    if not secret:
        return True  # No secret configured — skip verification
    expected = "sha256=" + hmac.new(
        secret.encode(), payload, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


@fastapi_app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "ticket-forge"}


@fastapi_app.post("/webhooks/github")
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str = Header(""),
    x_github_event: str = Header(""),
) -> dict:
    """Handle GitHub webhook events.

    Listens for `issue_comment` events where the comment body contains `/fix`
    on a pull request, triggering the fix-comments workflow.
    """
    body = await request.body()
    settings = get_settings()

    if not _verify_github_signature(body, x_hub_signature_256, settings.github_webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()

    if x_github_event == "issue_comment":
        action = payload.get("action")
        comment_body = payload.get("comment", {}).get("body", "")
        issue = payload.get("issue", {})
        is_pr = "pull_request" in issue

        if action == "created" and is_pr and "/fix" in comment_body:
            pr_number = issue["number"]
            logger.info("Received /fix command on PR #%d", pr_number)
            background_tasks.add_task(_run_fix_comments, pr_number)
            return {"status": "accepted", "pr": pr_number}

    return {"status": "ignored"}


@fastapi_app.post("/webhooks/jira")
async def jira_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict:
    """Handle Jira webhook events.

    Listens for issue assignment events and triggers the run-ticket workflow.
    """
    payload = await request.json()

    event = payload.get("webhookEvent", "")
    issue = payload.get("issue", {})
    ticket_key = issue.get("key", "")

    # Trigger on issue updated with assignee change
    if event in ("jira:issue_updated", "jira:issue_created"):
        changelog = payload.get("changelog", {})
        items = changelog.get("items", [])
        assignee_changed = any(item.get("field") == "assignee" for item in items)

        if assignee_changed and ticket_key:
            logger.info("Jira ticket %s assigned — triggering run_ticket", ticket_key)
            background_tasks.add_task(_run_ticket, ticket_key)
            return {"status": "accepted", "ticket": ticket_key}

    return {"status": "ignored"}


def _run_fix_comments(pr_number: int) -> None:
    """Background task: address PR review comments."""
    try:
        settings = get_settings()
        from ticket_forge.orchestrator import Orchestrator

        orch = Orchestrator(settings)
        orch.fix_comments(pr_number)
    except Exception:
        logger.exception("Failed to fix comments on PR #%d", pr_number)


def _run_ticket(ticket_key: str) -> None:
    """Background task: run full ticket→PR workflow."""
    try:
        settings = get_settings()
        from ticket_forge.orchestrator import Orchestrator

        orch = Orchestrator(settings)
        orch.run_ticket(ticket_key)
    except Exception:
        logger.exception("Failed to process ticket %s", ticket_key)
