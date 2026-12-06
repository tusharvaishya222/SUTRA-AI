"""M3 single-origin hosting: hosted-mode guards, /api/session limits, static UI serving."""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app

SECRET = "x" * 40


def _app(tmp_path: Path, **kw):
    settings = Settings(_env_file=None, database_url=str(tmp_path / "h.db"), **kw)
    return create_app(
        container=build_container(
            settings=settings, db_path=tmp_path / "h.db", artifact_dir=tmp_path / "a"
        )
    )


def _hosted(tmp_path: Path, **kw):
    base = {
        "sutra_env": "hybrid",
        "sutra_hosted": True,
        "sutra_jwt_secret": SECRET,
    }
    return _app(tmp_path, **{**base, **kw})


@pytest.mark.integration
@pytest.mark.parametrize(
    "override, problem",
    [
        ({"sutra_jwt_secret": "dev-local-jwt-secret-change-me"}, "SUTRA_JWT_SECRET"),
        ({"sutra_jwt_secret": "short"}, "SUTRA_JWT_SECRET"),
    ],
)
def test_hosted_mode_refuses_unsafe_settings(tmp_path: Path, override, problem) -> None:
    with pytest.raises(RuntimeError, match=problem):
        _hosted(tmp_path, **override)


@pytest.mark.integration
def test_hosted_session_needs_no_access_code(tmp_path: Path) -> None:
    app = _hosted(tmp_path)
    with TestClient(app, client=("203.0.113.9", 5000)) as c:
        ok = c.post("/api/session", json={"role": "support_engineer"})
        assert ok.status_code == 200 and ok.json()["token"]


@pytest.mark.integration
def test_session_requests_are_rate_limited_per_client_ip(tmp_path: Path) -> None:
    app = _hosted(tmp_path, session_requests_per_min=3)
    body = {"role": "support_engineer"}
    with TestClient(app) as c:
        # Cloud Run appends the real client IP last; a forged left-hand entry changes nothing.
        a = {"X-Forwarded-For": "1.2.3.4, 203.0.113.7"}
        forged = {"X-Forwarded-For": "9.9.9.9, 203.0.113.7"}
        assert [c.post("/api/session", json=body, headers=a).status_code for _ in range(3)] == [
            200,
            200,
            200,
        ]
        assert c.post("/api/session", json=body, headers=forged).status_code == 429
        other = {"X-Forwarded-For": "198.51.100.9"}
        assert c.post("/api/session", json=body, headers=other).status_code == 200


@pytest.mark.integration
def test_static_ui_is_served_after_api_routes_and_page_loads_open_no_live_session(
    tmp_path: Path,
) -> None:
    ui = tmp_path / "out"
    (ui / "voice").mkdir(parents=True)
    (ui / "index.html").write_text("<html>home</html>", encoding="utf-8")
    (ui / "voice" / "index.html").write_text("<html>voice</html>", encoding="utf-8")
    (ui / "404.html").write_text("<html>missing</html>", encoding="utf-8")
    app = _hosted(tmp_path, static_dir=str(ui))
    with TestClient(app) as c:
        assert "home" in c.get("/").text
        assert "voice" in c.get("/voice/").text
        assert "voice" in c.get("/voice").text  # redirected to /voice/
        assert c.get("/healthz").json()["status"] == "ok"
        assert c.get("/api/health").json()["status"] == "ok"  # Cloud Run reserves /healthz
        assert c.get("/health").json()["status"] == "ok"
        assert c.get("/nope/").status_code == 404
    assert not app.state.container.__dict__.get("live_session_counts")


@pytest.mark.integration
def test_no_static_dir_keeps_api_only(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as c:
        assert c.get("/").status_code == 404
