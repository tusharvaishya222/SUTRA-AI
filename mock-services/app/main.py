"""FastAPI entrypoint for Sutra permanent mock enterprise services."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware

from .models import (
    BriefRecord,
    CreateRfeRequest,
    InspectionState,
    JiraCaveat,
    RfeTicket,
    SendBriefRequest,
    SlackNotification,
    SlackNotifyRequest,
    StagedPackReceipt,
    StagePackRequest,
    TenantRecord,
)
from .store import MockServicesStore


def create_app(fixtures_dir: Path | None = None) -> FastAPI:
    """Create and configure the standalone mock enterprise services app."""
    env_dir = os.environ.get("MOCK_FIXTURES_DIR")
    resolved_dir = fixtures_dir or (Path(env_dir) if env_dir else None)
    store = MockServicesStore(fixtures_dir=resolved_dir)

    application = FastAPI(
        title="Sutra Mock Enterprise Services",
        version="0.1.0",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.state.store = store

    @application.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "sutra-mock-services"}

    @application.get("/tenants", response_model=list[TenantRecord])
    async def list_tenants() -> list[TenantRecord]:
        return store.list_tenants()

    @application.get("/tenants/{tenant_id}", response_model=TenantRecord)
    async def get_tenant(tenant_id: str) -> TenantRecord:
        tenant = store.get_tenant(tenant_id)
        if tenant is None:
            raise HTTPException(status_code=404, detail=f"Tenant '{tenant_id}' not found")
        return tenant

    @application.get("/jira/caveats", response_model=list[JiraCaveat])
    async def get_jira_caveats(
        product: str | None = Query(default=None),
        connector: str | None = Query(default=None),
    ) -> list[JiraCaveat]:
        return store.list_caveats(product=product, connector=connector)

    @application.post(
        "/jira/tickets",
        response_model=RfeTicket,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_rfe_ticket(payload: CreateRfeRequest) -> RfeTicket:
        return store.create_rfe(payload)

    @application.get("/jira/tickets", response_model=list[RfeTicket])
    async def list_rfe_tickets() -> list[RfeTicket]:
        return store.list_rfe_tickets()

    @application.post(
        "/staging/stage-pack",
        response_model=StagedPackReceipt,
        status_code=status.HTTP_201_CREATED,
    )
    async def stage_pack(payload: StagePackRequest) -> StagedPackReceipt:
        receipt = store.stage_pack(payload)
        if receipt is None:
            raise HTTPException(status_code=404, detail=f"Tenant '{payload.tenant_id}' not found")
        return receipt

    @application.post(
        "/mailer/briefs",
        response_model=BriefRecord,
        status_code=status.HTTP_201_CREATED,
    )
    async def send_brief(payload: SendBriefRequest) -> BriefRecord:
        return store.send_brief(payload)

    @application.get("/mailer/briefs/{brief_id}", response_model=BriefRecord)
    async def get_brief(brief_id: str) -> BriefRecord:
        brief = store.get_brief(brief_id)
        if brief is None:
            raise HTTPException(status_code=404, detail=f"Brief '{brief_id}' not found")
        return brief

    @application.post(
        "/slack/notify",
        response_model=SlackNotification,
        status_code=status.HTTP_201_CREATED,
    )
    async def notify_slack(payload: SlackNotifyRequest) -> SlackNotification:
        return store.notify_slack(payload)

    @application.get("/slack/threads")
    async def list_slack_threads() -> list[dict[str, Any]]:
        return store.list_slack_threads()

    @application.get("/inspection/state", response_model=InspectionState)
    async def get_inspection_state() -> InspectionState:
        return store.inspection_state()

    @application.post("/inspection/reset")
    async def reset_inspection_state() -> dict[str, str]:
        store.reset()
        return {"status": "reset"}

    return application


app = create_app()
