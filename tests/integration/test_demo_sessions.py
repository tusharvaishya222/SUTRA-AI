"""Server-issued demo sessions: persona allowlist, access code, token-only WebSocket auth."""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app


def _app(tmp_path: Path, **kw):
    settings = Settings(database_url=str(tmp_path / "s.db"), **kw)
    return create_app(
        container=build_container(
            settings=settings, db_path=tmp_path / "s.db", artifact_dir=tmp_path / "a"
        )
    )


@pytest.mark.integration
def test_hosted_session_requires_access_code_and_allowlisted_persona(tmp_path: Path) -> None:
    app = _app(
        tmp_path,
        sutra_env="hybrid",
        demo_access_code="judge-2026",
        demo_personas="support_engineer,core_dev",
    )
    with TestClient(app) as c:
        assert c.post("/api/session", json={"role": "support_engineer"}).status_code == 401
        assert (
            c.post(
                "/api/session", json={"role": "support_engineer", "access_code": "nope"}
            ).status_code
            == 401
        )
        assert (
            c.post(
                "/api/session", json={"role": "security_lead", "access_code": "judge-2026"}
            ).status_code
            == 403
        )
        ok = c.post("/api/session", json={"role": "core_dev", "access_code": "judge-2026"}).json()
        assert ok["role"] == "core_dev" and ok["user_id"].startswith("reviewer-")
        other = c.post(
            "/api/session", json={"role": "core_dev", "access_code": "judge-2026"}
        ).json()
        assert other["user_id"] != ok["user_id"], "every reviewer gets their own identity"

        # Demo headers and ?role= are refused outside mock mode; the token is accepted.
        assert (
            c.get("/api/console/metrics", headers={"X-Sutra-Demo-Role": "core_dev"}).status_code
            == 401
        )
        auth = {"Authorization": f"Bearer {ok['token']}"}
        assert c.get("/api/console/metrics", headers=auth).status_code == 200

        with c.websocket_connect("/ws/voice/s1") as ws:  # first-message auth, no token in URL
            ws.send_json({"type": "auth", "token": ok["token"]})
            ready = ws.receive_json()
            assert ready["type"] == "session.ready" and ready["role"] == "core_dev"
        with c.websocket_connect("/ws/voice/s2") as ws:
            ws.send_json({"type": "auth", "token": "forged"})
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        with (
            c.websocket_connect("/ws/voice/s3?role=security_lead") as ws,
            pytest.raises(WebSocketDisconnect),
        ):
            ws.receive_json()


@pytest.mark.integration
def test_hosted_without_code_only_serves_loopback(tmp_path: Path) -> None:
    app = _app(tmp_path, sutra_env="hybrid")
    with TestClient(app) as c:  # TestClient's client host is "testclient", not loopback
        assert c.post("/api/session", json={"role": "support_engineer"}).status_code == 401


@pytest.mark.integration
def test_mock_mode_issues_sessions_without_code(tmp_path: Path) -> None:
    app = _app(tmp_path, sutra_env="mock")
    with TestClient(app) as c:
        assert c.post("/api/session", json={"role": "support_engineer"}).status_code == 200
