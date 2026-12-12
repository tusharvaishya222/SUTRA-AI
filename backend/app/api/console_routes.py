"""Governance Console REST routes: Capabilities, Drift, Review Queue & Metrics HUD."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.agent.github_repo_sync import validate_github_repo_url
from app.agent.knowledge_builder import DailyLLMBudgetExceededError
from app.agent.real_prs import find_by_sha, load_labelled_prs, summarize, verdict
from app.api.webhook_routes import process_github_event
from app.core.acl import (
    assert_permission,
    project_capability_record,
    project_drift_alert,
)
from app.core.auth import UserContext, get_current_user
from app.core.container import SutraContainer
from app.core.telemetry import summarize_hud_metrics

router = APIRouter(prefix="/api/console", tags=["console"])


PINNED_REPO = "openbao/openbao"


class SyncRepoRequest(BaseModel):
    repo_url: str
    branch: str = "main"
    skip_network: bool = False


def _container(request: Request) -> SutraContainer:
    return request.app.state.container


@router.get("/repo-status")
async def get_repo_status(
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    container = _container(request)
    status_data = container.repo_sync.get_status(
        include_local_path=user_ctx.can_view_code_provenance
    )
    # The hosted demo is shared by every reviewer, so it stays on openbao/openbao.
    return {"role": user_ctx.role, "pinned": container.settings.sutra_hosted, **status_data}


@router.post("/sync-repo")
async def sync_github_repo(
    body: SyncRepoRequest,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    assert_permission(user_ctx, "sync_repo")
    container = _container(request)
    if container.settings.sutra_hosted:
        try:
            slug, _ = validate_github_repo_url(body.repo_url)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if slug.lower() != PINNED_REPO:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "This shared demo is pinned to openbao/openbao. "
                    "Run Sutra locally to sync another repository."
                ),
            )
    try:
        synced = await container.repo_sync.sync_repo(
            repo_url=body.repo_url,
            branch=body.branch,
            skip_network=body.skip_network,
            submitted_by=user_ctx.user_id,
            source_role=user_ctx.role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    await container.store.append_audit_log(
        {
            "session_id": "console",
            "user_id": user_ctx.user_id,
            "user_role": user_ctx.role,
            "event_type": "github_repo_synced",
            "details_json": {
                "repo_slug": synced["repo_slug"],
                "branch": synced["branch"],
                "capabilities_count": synced["capabilities_count"],
                "review_item_id": synced.get("review_item_id"),
            },
        }
    )
    return {"role": user_ctx.role, **synced}


@router.get("/capabilities")
async def get_capabilities(
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
    product: str = Query(default="PostgreSQL 16"),
    connector: str = Query(default="pg-connector"),
) -> dict[str, Any]:
    container = _container(request)
    rows = await container.store.get_matrix(product=product, connector=connector)
    projected = [project_capability_record(row, user_ctx) for row in rows]
    return {
        "product": product,
        "connector": connector,
        "role": user_ctx.role,
        "can_view_code_provenance": user_ctx.can_view_code_provenance,
        "items": projected,
    }


@router.get("/drift")
async def list_drift_alerts(
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
    alert_status: str | None = Query(default=None, alias="status"),
) -> dict[str, Any]:
    assert_permission(user_ctx, "view_drift_summary")
    container = _container(request)
    rows = await container.store.list_drift_alerts(status=alert_status)
    return {
        "role": user_ctx.role,
        "items": [project_drift_alert(row, user_ctx) for row in rows],
    }


@router.get("/real-prs")
async def list_real_prs(
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    """Hand-labelled merged openbao/openbao PRs available for replay (no diffs)."""
    container = _container(request)
    items = [summarize(r) for r in load_labelled_prs(container.settings.drift_labels_path)]
    # Labelled drift first, newest first within each group.
    items.sort(key=lambda r: r["merged"], reverse=True)
    items.sort(key=lambda r: not r["expected_drift"])
    uses_gemini = (
        container.settings.sutra_env in ("hybrid", "gcp")
        and container.settings.text_llm_provider == "vertex"
    )
    return {
        "role": user_ctx.role,
        "detector": "gemini" if uses_gemini else "rules",
        "items": items,
    }


@router.post("/real-prs/{commit_sha}/replay")
async def replay_real_pr(
    commit_sha: str,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    """Run Sutra's drift check on a stored real openbao PR diff. Nothing is sent upstream."""
    assert_permission(user_ctx, "fix_drift")
    container = _container(request)
    row = find_by_sha(load_labelled_prs(container.settings.drift_labels_path), commit_sha)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Labelled PR not found")
    try:
        result = await container.knowledge_builder.analyze_pr_event(
            pr_number=int(row.get("pr_number") or 0),
            commit_sha=str(row["commit_sha"]),
            connector=str(row.get("connector", "")),
            code_path=str(row.get("code_path", "")),
            doc_path=str(row.get("doc_path", "")),
            diff_text=str(row.get("diff_text", "")),
            doc_excerpt=str(row.get("doc_excerpt", "")),
        )
    except DailyLLMBudgetExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    pr = summarize(row)
    await container.store.append_audit_log(
        {
            "session_id": "console",
            "user_id": user_ctx.user_id,
            "user_role": user_ctx.role,
            "event_type": "real_pr_replayed",
            "details_json": {
                "commit_sha": pr["commit_sha"],
                "drift_detected": result["drift_detected"],
                "expected_drift": pr["expected_drift"],
            },
        }
    )
    return {
        "pr": pr,
        "drift_detected": result["drift_detected"],
        "alert_id": result["alert_id"],
        "reason": result["reason"],
        "model_id": result["model_id"],
        "verdict": verdict(pr["expected_drift"], bool(result["drift_detected"])),
    }


@router.post("/drift/{alert_id}/fix")
async def mark_drift_fixed(
    alert_id: str,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    assert_permission(user_ctx, "fix_drift")
    container = _container(request)
    updated = await container.store.update_drift_status(alert_id, "doc_fixed")
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drift alert not found")
    await container.store.append_audit_log(
        {
            "session_id": "console",
            "user_id": user_ctx.user_id,
            "user_role": user_ctx.role,
            "event_type": "drift_resolved",
            "details_json": {"alert_id": alert_id, "new_status": "doc_fixed"},
        }
    )
    return {"id": alert_id, "status": "doc_fixed"}


@router.post("/drift/{alert_id}/ignore")
async def ignore_drift(
    alert_id: str,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    assert_permission(user_ctx, "ignore_drift")
    container = _container(request)
    updated = await container.store.update_drift_status(alert_id, "ignored")
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Drift alert not found")
    await container.store.append_audit_log(
        {
            "session_id": "console",
            "user_id": user_ctx.user_id,
            "user_role": user_ctx.role,
            "event_type": "drift_ignored",
            "details_json": {"alert_id": alert_id, "new_status": "ignored"},
        }
    )
    return {"id": alert_id, "status": "ignored"}


@router.get("/review-queue")
async def list_review_queue(
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
    item_status: str | None = Query(default=None, alias="status"),
) -> dict[str, Any]:
    container = _container(request)
    rows = await container.store.list_review_items(status=item_status)
    items = []
    for row in rows:
        payload = row["payload_json"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        items.append({**row, "payload": payload})
    return {"role": user_ctx.role, "items": items}


@router.post("/review-queue/{item_id}/approve")
async def approve_review_item(
    item_id: str,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    assert_permission(user_ctx, "approve_review")
    container = _container(request)
    item = await container.store.approve_review_item(item_id, reviewer=user_ctx.user_id, approved=True)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pending review item not found",
        )
    promoted = await container.knowledge_builder.promote_review_item(item, approver=user_ctx.user_id)
    await container.store.append_audit_log(
        {
            "session_id": "console",
            "user_id": user_ctx.user_id,
            "user_role": user_ctx.role,
            "event_type": "review_approved",
            "details_json": {"item_id": item_id, "capability_id": promoted["id"]},
        }
    )
    return {"item": item, "promoted_capability_id": promoted["id"]}


@router.post("/review-queue/{item_id}/reject")
async def reject_review_item(
    item_id: str,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    assert_permission(user_ctx, "approve_review")
    container = _container(request)
    item = await container.store.approve_review_item(item_id, reviewer=user_ctx.user_id, approved=False)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pending review item not found",
        )
    rejected = await container.knowledge_builder.reject_review_item(item, reviewer=user_ctx.user_id)
    await container.store.append_audit_log(
        {
            "session_id": "console",
            "user_id": user_ctx.user_id,
            "user_role": user_ctx.role,
            "event_type": "review_rejected",
            "details_json": {"item_id": item_id, "capability_ids": rejected},
        }
    )
    return {"item": item}


@router.get("/metrics")
async def get_metrics_hud(
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    container = _container(request)
    events = await container.store.list_telemetry_events(limit=500)
    summary = summarize_hud_metrics(
        events,
        open_drift_alerts=len(await container.store.list_drift_alerts(status="open")),
        pending_reviews=len(await container.store.list_review_items(status="pending")),
    )
    return {"role": user_ctx.role, **summary}


class SampleWebhookRequest(BaseModel):
    pr_number: int
    title: str = ""
    diff_text: str
    doc_excerpt: str = ""


@router.post("/sample-webhook")
async def send_sample_webhook(
    body: SampleWebhookRequest,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    """The console's "Send a sample webhook" button: a made-up merged PR, role-checked.

    It runs the same drift check as a real GitHub webhook, on the synced repository, without
    fetching anything from GitHub (the diff comes from the request) and without signatures,
    because the caller is an authenticated console user, not GitHub.
    """
    assert_permission(user_ctx, "sync_repo")
    container = _container(request)
    if len(body.diff_text) > 20_000:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Diff too large")
    event = {
        "action": "closed",
        "number": body.pr_number,
        "pull_request": {
            "number": body.pr_number,
            "merged": True,
            "merge_commit_sha": f"sample-{body.pr_number}",
            "title": body.title,
        },
        "repository": {"full_name": container.repo_sync.repo_slug},
        "diff_text": body.diff_text,
        "doc_excerpt": body.doc_excerpt,
    }
    result = await process_github_event(container, event, "pull_request")
    await container.store.append_audit_log(
        {
            "session_id": "console",
            "user_id": user_ctx.user_id,
            "user_role": user_ctx.role,
            "event_type": "sample_webhook_sent",
            "details_json": {"pr_number": body.pr_number},
        }
    )
    return {"role": user_ctx.role, **result}
