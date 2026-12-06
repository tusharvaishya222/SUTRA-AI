"""Sutra must never write to openbao/openbao (or any synced repo) or ping its maintainers.

Every outward action (RFE, staged pack, brief, Slack alert) goes to the local mock-services
server, and git is only ever used to clone, fetch or pull.
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from app.adapters.mock.action_http_clients import HttpMockEnterpriseClients
from app.agent.github_repo_sync import (
    UpstreamWriteRefusedError,
    assert_read_only_git,
    git_subcommand,
)
from app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "args",
    [
        ["-C", "/repo", "push", "origin", "main"],
        ["push", "--force"],
        ["-C", "/repo", "commit", "-m", "x"],
        ["-C", "/repo", "tag", "v9.9.9"],
        ["-C", "/repo", "remote", "set-url", "origin", "git@github.com:openbao/openbao.git"],
        ["-c", "credential.helper=store", "push"],
        ["-C", "/repo", "send-email", "patch"],
        [],
    ],
)
def test_git_guard_refuses_anything_but_read_only(args: list[str]) -> None:
    with pytest.raises(UpstreamWriteRefusedError):
        assert_read_only_git(args)


@pytest.mark.parametrize(
    ("args", "sub"),
    [
        (["clone", "--depth", "1", "https://github.com/openbao/openbao.git", "/tmp/x"], "clone"),
        (["-C", "/repo", "fetch", "--depth", "1", "origin"], "fetch"),
        (["-C", "/repo", "pull", "--ff-only"], "pull"),
    ],
)
def test_git_guard_allows_clone_fetch_pull(args: list[str], sub: str) -> None:
    assert git_subcommand(args) == sub
    assert_read_only_git(args)


@pytest.mark.parametrize(
    "url",
    ["https://api.github.com", "https://github.com/openbao/openbao", "https://uploads.github.com"],
)
def test_mock_action_clients_refuse_github(url: str) -> None:
    with pytest.raises(ValueError):
        HttpMockEnterpriseClients(base_url=url)


def test_default_action_target_is_local_mock_services() -> None:
    host = httpx.URL(Settings().mock_services_url).host
    assert host in {"127.0.0.1", "localhost"}


async def test_rfe_to_code_owner_goes_to_mock_jira_only() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ticket_id": "RFE-1"})

    client = httpx.AsyncClient(
        base_url="http://127.0.0.1:8010", transport=httpx.MockTransport(handler)
    )
    clients = HttpMockEnterpriseClients(base_url="http://127.0.0.1:8010", client=client)
    await clients.create_rfe_ticket(
        product="PostgreSQL 16",
        connector="pg-connector",
        requested_capability="kerberos_fips",
        owner_handle="@openbao/openbao-org-maintainers",
    )
    await client.aclose()
    assert [(r.method, r.url.host, r.url.path) for r in seen] == [
        ("POST", "127.0.0.1", "/jira/tickets")
    ]


def test_no_source_sends_writes_to_github() -> None:
    """No app module that mentions GitHub makes a non-GET HTTP call."""
    write_call = re.compile(r"\b(client|http|httpx|session)\.(post|put|patch|delete)\(")
    offenders = []
    for root in ("backend/app", "mock-services/app"):
        for path in (REPO_ROOT / root).rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "github.com" in text and write_call.search(text):
                offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == []
