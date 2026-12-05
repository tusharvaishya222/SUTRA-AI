"""Pydantic v2 schemas for permanent mock enterprise services."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TenantRecord(BaseModel):
    tenant_id: str
    name: str
    pam_version: str
    installed_packs: dict[str, str]
    staging_env_url: str
    primary_contact_email: str
    staged_packs: dict[str, str] = Field(default_factory=dict)


class JiraCaveat(BaseModel):
    ticket_id: str
    product: str
    connector: str
    affected_versions: list[str]
    fixed_in_version: str | None = None
    severity: str
    summary_public: str
    internal_notes: str
    status: str


class CreateRfeRequest(BaseModel):
    product: str
    connector: str
    requested_capability: str
    owner_handle: str
    requester: str = "sutra-agent"
    idempotency_key: str | None = None


class RfeTicket(BaseModel):
    ticket_id: str
    product: str
    connector: str
    requested_capability: str
    owner_handle: str
    requester: str
    status: str = "open"
    created_at: str


class StagePackRequest(BaseModel):
    tenant_id: str
    connector: str
    target_version: str
    requested_by: str = "sutra-agent"
    idempotency_key: str | None = None


class StagedPackReceipt(BaseModel):
    staging_id: str
    tenant_id: str
    connector: str
    target_version: str
    staging_env_url: str
    status: str = "staged"
    staged_at: str


class SendBriefRequest(BaseModel):
    tenant_id: str
    recipient_email: str
    product: str
    connector: str
    summary_points: list[str]
    citations: list[str] = Field(default_factory=list)
    idempotency_key: str | None = None


class BriefRecord(BaseModel):
    brief_id: str
    tenant_id: str
    recipient_email: str
    product: str
    connector: str
    summary_points: list[str]
    citations: list[str]
    created_at: str


class SlackNotifyRequest(BaseModel):
    channel: str
    message: str
    connector: str | None = None


class SlackNotification(BaseModel):
    notification_id: str
    channel: str
    message: str
    connector: str | None = None
    sent_at: str


class InspectionState(BaseModel):
    staged_packs_count: int
    rfe_tickets_count: int
    sent_briefs_count: int
    slack_notifications_count: int
    staged_packs: list[StagedPackReceipt]
    rfe_tickets: list[RfeTicket]
    sent_briefs: list[BriefRecord]
    slack_notifications: list[SlackNotification]
