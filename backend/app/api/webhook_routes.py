"""GitHub PR merge webhook route (native GitHub & normalized JSON) triggering KnowledgeBuilder PR-drift checks."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any

import httpx
from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel, ValidationError

from app.agent.github_repo_sync import infer_connector_and_paths
from app.agent.knowledge_builder import DailyLLMBudgetExceededError
from app.core.container import SutraContainer

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])

_ALLOWED_DIFF_URL_RE = re.compile(r"^https://(?:api\.)?github\.com/")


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


async def _fetch_github_diff(diff_url: str, github_token: str) -> str:
    if not _ALLOWED_DIFF_URL_RE.match(diff_url):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="diff_url must target https://github.com/ or https://api.github.com/",
        )
    headers = {"Accept": "application/vnd.github.v3.diff"}
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        resp = await client.get(diff_url, headers=headers)
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to fetch PR diff from GitHub: {resp.status_code}",
            )
        return resp.text


def _read_local_doc_excerpt(container: SutraContainer, doc_path: str) -> str:
    repo_root = container.repo_sync.local_path.resolve()
    candidate = (repo_root / doc_path).resolve()
    if candidate != repo_root and repo_root in candidate.parents and candidate.is_file():
        return candidate.read_text(encoding="utf-8", errors="ignore")[:500]
    return ""


DEFAULT_WEBHOOK_SECRET = "dev-local-webhook-secret"


def _check_signature(container: SutraContainer, raw_body: bytes, signature: str | None) -> None:
    """Public deployments (hosted demo, gcp) only accept webhooks signed with a real secret."""
    settings = container.settings
    public = settings.sutra_env == "gcp" or settings.sutra_hosted
    if public and settings.github_webhook_secret == DEFAULT_WEBHOOK_SECRET:
        # The default secret is in the source code, so it proves nothing.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="GitHub webhooks are not configured on this deployment",
        )
    if (public or signature is not None) and not _verify_signature(
        raw_body, signature, settings.github_webhook_secret
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid GitHub webhook signature",
        )


async def _handle_github_webhook(
    *,
    request: Request,
    x_hub_signature_256: str | None,
    x_github_event: str | None,
) -> dict[str, Any]:
    container: SutraContainer = request.app.state.container
    raw_body = await request.body()
    _check_signature(container, raw_body, x_hub_signature_256)

    try:
        body: dict[str, Any] = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON webhook payload",
        ) from exc
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON webhook payload"
        )
    return await process_github_event(container, body, x_github_event)


async def process_github_event(
    container: SutraContainer, body: dict[str, Any], x_github_event: str | None
) -> dict[str, Any]:
    """Run Sutra's drift check on a (verified or role-checked) GitHub event body."""
    if x_github_event == "ping" or (
        "zen" in body and "pull_request" not in body and "pr_number" not in body
    ):
        return {
            "ok": True,
            "event": "ping",
            "zen": str(body.get("zen", "")),
            "hook_id": body.get("hook_id"),
        }

    if x_github_event == "pull_request" or "pull_request" in body:
        pr = body.get("pull_request") or {}
        action = str(body.get("action") or "")
        merged = bool(pr.get("merged", False))
        pr_number = int(pr.get("number") or body.get("number") or 0)
        if action != "closed" or not merged:
            return {
                "ok": True,
                "ignored": True,
                "reason": "pr_not_merged",
                "action": action,
                "pr_number": pr_number,
            }

        repo_info = body.get("repository") or {}
        repo_full_name = str(repo_info.get("full_name") or container.repo_sync.repo_slug)
        head_info = pr.get("head") or {}
        commit_sha = str(
            pr.get("merge_commit_sha") or head_info.get("sha") or f"pr-{pr_number}"
        )

        diff_text = str(body.get("diff_text") or "")
        if not diff_text and pr.get("diff_url"):
            diff_text = await _fetch_github_diff(
                str(pr["diff_url"]), container.settings.github_token
            )

        inferred_connector, inferred_code, inferred_doc = infer_connector_and_paths(diff_text)
        connector = str(body.get("connector") or inferred_connector)
        code_path = str(body.get("code_path") or inferred_code)
        doc_path = str(body.get("doc_path") or inferred_doc)
        doc_excerpt = str(body.get("doc_excerpt") or "") or _read_local_doc_excerpt(
            container, doc_path
        )

        try:
            result = await container.knowledge_builder.analyze_pr_event(
                pr_number=pr_number,
                commit_sha=commit_sha,
                connector=connector,
                code_path=code_path,
                doc_path=doc_path,
                diff_text=diff_text,
                doc_excerpt=doc_excerpt,
            )
        except DailyLLMBudgetExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=str(exc),
            ) from exc

        return {
            **result,
            "source": "github_native_webhook",
            "repo_full_name": repo_full_name,
        }

    try:
        payload = GitHubPrWebhookPayload.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc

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


@router.post("/github/pr")
async def github_pr_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    x_github_event: str | None = Header(default=None),
) -> dict[str, Any]:
    return await _handle_github_webhook(
        request=request,
        x_hub_signature_256=x_hub_signature_256,
        x_github_event=x_github_event,
    )


@router.post("/github")
async def github_root_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    x_github_event: str | None = Header(default=None),
) -> dict[str, Any]:
    return await _handle_github_webhook(
        request=request,
        x_hub_signature_256=x_hub_signature_256,
        x_github_event=x_github_event,
    )
