"""Shareable verified compatibility brief retrieval route."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from app.core.auth import UserContext
from app.core.container import SutraContainer
from app.core.dlp import scan_and_sanitize

router = APIRouter(prefix="/api/briefs", tags=["briefs"])

_PUBLIC_BRIEF_VIEWER = UserContext(user_id="brief-viewer", role="support_engineer")


@router.get("/{brief_id}")
async def get_brief(brief_id: str, request: Request) -> dict[str, Any]:
    container: SutraContainer = request.app.state.container
    brief = await container.artifacts.load_json(f"briefs/{brief_id}.json")
    if brief is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Brief not found")

    # Defensive DLP pass on client-facing brief retrieval
    brief["summary_points"] = [
        scan_and_sanitize(pt, _PUBLIC_BRIEF_VIEWER, is_client_brief=True).sanitized_text
        for pt in brief.get("summary_points", [])
    ]
    brief["citations"] = [
        scan_and_sanitize(c, _PUBLIC_BRIEF_VIEWER, is_client_brief=True).sanitized_text
        for c in brief.get("citations", [])
    ]
    return brief
