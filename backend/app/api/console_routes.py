"""Governance Console REST routes: Capabilities, Drift, Review Queue & Metrics HUD."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.core.acl import (
    assert_permission,
    project_capability_record,
    project_drift_alert,
)
from app.core.auth import UserContext, get_current_user
from app.core.container import SutraContainer
from app.core.telemetry import summarize_hud_metrics

router = APIRouter(prefix="/api/console", tags=["console"])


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
    return {"role": user_ctx.role, **status_data}


@router.post("/sync-repo")
async def sync_github_repo(
    body: SyncRepoRequest,
    request: Request,
    user_ctx: Annotated[UserContext, Depends(get_current_user)],
) -> dict[str, Any]:
    assert_permission(user_ctx, "sync_repo")
    container = _container(request)
    try:
        synced = await container.repo_sync.sync_repo(
            repo_url=body.repo_url,
            branch=body.branch,
            skip_network=body.skip_network,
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
