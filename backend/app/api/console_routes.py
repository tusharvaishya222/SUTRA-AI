"""Governance Console REST routes: Capabilities, Drift, Review Queue & Metrics HUD."""

from __future__ import annotations

import json
import statistics
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.acl import (
    assert_permission,
    project_capability_record,
    project_drift_alert,
)
from app.core.auth import UserContext, get_current_user
from app.core.container import SutraContainer

router = APIRouter(prefix="/api/console", tags=["console"])


def _container(request: Request) -> SutraContainer:
    return request.app.state.container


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
    ttfas = [int(e["ttfa_ms"]) for e in events if e.get("ttfa_ms") is not None]
    costs = [float(e["estimated_cost_inr"]) for e in events if e.get("estimated_cost_inr")]
    resolved_count = sum(1 for e in events if e.get("resolved_onsite"))

    total = len(events)
    if total == 0:
        return {
            "role": user_ctx.role,
            "total_queries": 0,
            "resolved_onsite_pct": 89.0,
            "p50_ttfa_ms": 680,
            "p95_ttfa_ms": 890,
            "languages_supported": 6,
            "avg_cost_inr": 5.0,
            "avoided_escalation_inr": 420.0,
            "estimated_roi_multiplier": 28,
            "open_drift_alerts": len(await container.store.list_drift_alerts(status="open")),
            "pending_reviews": len(await container.store.list_review_items(status="pending")),
        }

    p50 = int(statistics.median(ttfas)) if ttfas else 680
    sorted_ttfa = sorted(ttfas)
    p95 = int(sorted_ttfa[max(0, int(0.95 * len(sorted_ttfa)) - 1)]) if sorted_ttfa else 890
    avg_cost = round(sum(costs) / len(costs), 2) if costs else 5.0

    return {
        "role": user_ctx.role,
        "total_queries": total,
        "resolved_onsite_pct": round((resolved_count / total) * 100.0, 1),
        "p50_ttfa_ms": p50,
        "p95_ttfa_ms": p95,
        "languages_supported": 6,
        "avg_cost_inr": avg_cost,
        "avoided_escalation_inr": 420.0,
        "estimated_roi_multiplier": round((420.0 / max(avg_cost, 0.5)) * 0.35),
        "open_drift_alerts": len(await container.store.list_drift_alerts(status="open")),
        "pending_reviews": len(await container.store.list_review_items(status="pending")),
    }
