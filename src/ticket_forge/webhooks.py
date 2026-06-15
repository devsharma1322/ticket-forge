"""FastAPI webhook server.

Exposes two endpoints:

- `POST /webhooks/github` — Listens for GitHub issue-comment events.
  When someone comments `/fix` on a PR, triggers the fix-comments flow.
  Verifies the webhook signature if `GITHUB_WEBHOOK_SECRET` is set.

- `POST /webhooks/jira` — Listens for Jira issue-updated events.
  When a ticket is assigned, triggers the full ticket→PR flow.

Started via `ticket-forge serve --port 8000`.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import TYPE_CHECKING

from fastapi import FastAPI, Header, HTTPException, Request

if TYPE_CHECKING:
    from ticket_forge.config import Settings

logger = logging.getLogger(__name__)


def create_app(settings: Settings) -> FastAPI:
    web = FastAPI(title="ticket-forge webhooks")

    @web.post("/webhooks/github")
    async def github_webhook(
        request: Request,
        x_hub_signature_256: str | None = Header(None),
    ) -> dict[str, str]:
        body = await request.body()

        if settings.github_webhook_secret:
            if not x_hub_signature_256:
                raise HTTPException(status_code=401, detail="Missing signature")
            expected = "sha256=" + hmac.new(
                settings.github_webhook_secret.encode(),
                body,
                hashlib.sha256,
            ).hexdigest()
            if not hmac.compare_digest(expected, x_hub_signature_256):
                raise HTTPException(status_code=401, detail="Invalid signature")

        payload = await request.json()
        action = payload.get("action")
        comment_body = payload.get("comment", {}).get("body", "")

        if action == "created" and comment_body.strip().startswith("/fix"):
            pr_number = payload.get("issue", {}).get("number")
            if pr_number:
                from ticket_forge.orchestrator import Orchestrator

                orch = Orchestrator(settings)
                count = orch.fix_comments(pr_number)
                return {"status": "ok", "fixed": str(count)}

        return {"status": "ignored"}

    @web.post("/webhooks/jira")
    async def jira_webhook(request: Request) -> dict[str, str]:
        payload = await request.json()
        issue_key = payload.get("issue", {}).get("key")
        if issue_key:
            from ticket_forge.orchestrator import Orchestrator

            orch = Orchestrator(settings)
            # Webhooks are non-interactive: auto-fall back to a regular PR
            # if drafts are unsupported on the target repo.
            result = orch.run_ticket(issue_key, on_draft_unsupported=lambda: True)
            return {"status": "ok", "pr_url": result or ""}

        return {"status": "ignored"}

    return web
