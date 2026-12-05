"""GitHub PR merge webhook route triggering KnowledgeBuilder PR-drift checks."""

from __future__ import annotations

import hashlib
import hmac

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel

from app.agent.knowledge_builder import DailyLLMBudgetExceededError
from app.core.container import SutraContainer

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


class GitHubPrWebhookPayload(BaseModel):
    pr_number: int
    commit_sha: str
    connector: str
    code_path: str
    doc_path: str
    diff_text: str
    doc_excerpt: str = ""


def _verify_signature(body: bytes, signature_header: str | None, secret: str) -> bool:
    if not signature_header:
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


@router.post("/github/pr")
async def github_pr_webhook(
    request: Request,
    payload: GitHubPrWebhookPayload,
    x_hub_signature_256: str | None = Header(default=None),
) -> dict[str, object]:
    container: SutraContainer = request.app.state.container
    raw_body = await request.body()

    if (
        container.settings.sutra_env == "gcp" or x_hub_signature_256 is not None
    ) and not _verify_signature(
        raw_body, x_hub_signature_256, container.settings.github_webhook_secret
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid GitHub webhook signature",
        )

    try:
        return await container.knowledge_builder.analyze_pr_event(
            pr_number=payload.pr_number,
            commit_sha=payload.commit_sha,
            connector=payload.connector,
            code_path=payload.code_path,
            doc_path=payload.doc_path,
            diff_text=payload.diff_text,
            doc_excerpt=payload.doc_excerpt,
        )
    except DailyLLMBudgetExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
