"""Integration tests for the bidirectional WebSocket Voice Gateway (/ws/voice)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.audio import synthesize_pcm16_speech_cadence
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_SERVICES_DIR = REPO_ROOT / "mock-services"


def _load_mock_app():
    pkg_name = "sutra_mock_services_ws_test"
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        MOCK_SERVICES_DIR / "app" / "__init__.py",
        submodule_search_locations=[str(MOCK_SERVICES_DIR / "app")],
    )
    assert spec and spec.loader
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = pkg
    spec.loader.exec_module(pkg)

    main_spec = importlib.util.spec_from_file_location(
        f"{pkg_name}.main", MOCK_SERVICES_DIR / "app" / "main.py"
    )
    assert main_spec and main_spec.loader
    main_mod = importlib.util.module_from_spec(main_spec)
    sys.modules[f"{pkg_name}.main"] = main_mod
    main_spec.loader.exec_module(main_mod)
    return main_mod.create_app(REPO_ROOT / "fixtures" / "synthetic-enterprise")


def _drain_turn_messages(ws) -> tuple[list[dict], list[bytes]]:
    events: list[dict] = []
    audio_chunks: list[bytes] = []
    while True:
        msg = ws.receive()
        if msg["type"] == "websocket.close":
            break
        if msg.get("bytes") is not None:
            audio_chunks.append(msg["bytes"])
            # Wait until metrics.turn arrived and audio finishes or receive_json next
            if len(audio_chunks) >= 1 and any(e.get("type") == "metrics.turn" for e in events):
                # Drain remaining buffered frames quickly via a ping/utterance or check length
                break
        elif msg.get("text") is not None:
            import json

            parsed = json.loads(msg["text"])
            events.append(parsed)
            if parsed.get("type") == "metrics.turn" and len(audio_chunks) >= 1:
                break
    return events, audio_chunks


@pytest.mark.integration
async def test_ws_voice_rejects_unauthenticated_connection(tmp_path: Path) -> None:
    db_file = tmp_path / "ws_auth.db"
    container = build_container(
        settings=Settings(sutra_env="gcp", database_url=str(db_file)),
        db_path=db_file,
        artifact_dir=tmp_path / "artifacts",
    )
    await container.store.initialize()
    app = create_app(container=container)

    with TestClient(app) as client, client.websocket_connect("/ws/voice/sess-unauth") as ws:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == 4401


@pytest.mark.integration
async def test_ws_voice_finbank_barge_in_acl_and_confirmation_flow(tmp_path: Path) -> None:
    db_file = tmp_path / "ws_hero.db"
    await seed_database(
        db_path=db_file,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )

    mock_app = _load_mock_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_app), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=Settings(sutra_env="mock", database_url=str(db_file)),
            db_path=db_file,
            artifact_dir=tmp_path / "artifacts",
            repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
            http_client=mock_client,
        )
        await container.knowledge_builder.index_approved_knowledge()
        app = create_app(container=container)

        with TestClient(app) as client:
            # 1. Support engineer session: Hero Hinglish + Barge-In + Spoken "Haan"
            with client.websocket_connect("/ws/voice/sess-hero?role=support_engineer") as ws:
                ready = ws.receive_json()
                assert ready["type"] == "session.ready"
                assert ready["role"] == "support_engineer"

                ws.send_json(
                    {
                        "type": "session.start",
                        "tenant_id": "finbank",
                        "language_hint": "hi-Latn",
                        "noise_profile": "hvac_rack_70db",
                        "stream_chunk_delay_ms": 25,
                    }
                )
                assert ws.receive_json()["type"] == "session.ready"

                # Stream binary PCM16 uplink audio chunk
                ws.send_bytes(synthesize_pcm16_speech_cadence(duration_ms=80, sample_rate=16000))

                # Turn 1: Initial question (MD5/TLS -> longer stream) -> interrupt mid-stream!
                ws.send_json({"type": "text.utterance", "text": "PG 16 md5_tls rotation chalega?"})
                events1, chunks1 = _drain_turn_messages(ws)
                assert len(chunks1) >= 1
                assert any(e.get("type") == "metrics.turn" for e in events1)

                # Send mid-sentence barge-in while Turn 1 audio chunks are streaming
                ws.send_json({"type": "audio.vad_speech_start"})
                barge_msg = None
                for _ in range(25):
                    msg = ws.receive()
                    if msg.get("text"):
                        import json

                        data = json.loads(msg["text"])
                        if data.get("type") == "agent.barge_in":
                            barge_msg = data
                            break
                assert barge_msg is not None
                assert barge_msg["barge_in_cancel_ms"] < 150

                # Turn 2: Barge-in utterance with scram-sha-256
                ws.send_json({"type": "text.utterance", "text": "Ruko—auth scram-sha-256 hai!"})
                events2, chunks2 = _drain_turn_messages(ws)
                assert len(chunks2) >= 1

                agent_txt = next(
                    e["text"]
                    for e in events2
                    if e.get("type") == "transcript.final" and e.get("speaker") == "agent"
                )
                assert "v3.9" in agent_txt and "v3.8" in agent_txt
                assert "scram.go" not in agent_txt

                proof = next(e for e in events2 if e.get("type") == "proof.citation")
                assert proof["provenance_dev"] == []  # Strictly stripped for support_engineer
                assert any("PAM-4821" in c for c in proof["citations"])

                proposal = next(e for e in events2 if e.get("type") == "action.proposal")
                assert proposal["action_type"] == "send_compat_brief"

                # Drain remaining chunks from Turn 2 quickly before sending confirmation
                ws.send_json({"type": "session.start", "stream_chunk_delay_ms": 0})
                while True:
                    m = ws.receive()
                    if m.get("text") and '"session.ready"' in m["text"]:
                        break

                # Turn 3: Spoken "Haan bhej do" confirms & executes staging + brief
                ws.send_json({"type": "text.utterance", "text": "Haan bhej do"})
                events3, _ = _drain_turn_messages(ws)
                result = next(e for e in events3 if e.get("type") == "action.result")
                assert result["ok"] is True
                assert result["brief_url"].startswith("/briefs/?id=BRF-")
                assert result["staged_receipt"]["target_version"] == "v3.9"

            # Verify mock-services recorded exactly 1 staged pack and 1 sent brief
            state = (await mock_client.get("/inspection/state")).json()
            assert state["sent_briefs_count"] == 1
            assert state["staged_packs_count"] == 1

            # 2. Spoken "Nahi" and UI cancel must leave counts at 1
            with client.websocket_connect("/ws/voice/sess-cancel?role=support_engineer") as ws_c:
                assert ws_c.receive_json()["type"] == "session.ready"
                ws_c.send_json({"type": "session.start", "tenant_id": "finbank", "stream_chunk_delay_ms": 0})
                assert ws_c.receive_json()["type"] == "session.ready"
                ws_c.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
                ev_c1, _ = _drain_turn_messages(ws_c)
                prop_c = next(e for e in ev_c1 if e.get("type") == "action.proposal")
                ws_c.send_json(
                    {
                        "type": "action.confirm_ui",
                        "action_id": prop_c["action_id"],
                        "decision": "cancel",
                    }
                )
                cancel_res = None
                for _ in range(25):
                    m = ws_c.receive()
                    if m.get("text") and '"action.result"' in m["text"]:
                        import json

                        cancel_res = json.loads(m["text"])
                        break
                assert cancel_res is not None
                assert cancel_res["status"] == "cancelled"

            state_after_cancel = (await mock_client.get("/inspection/state")).json()
            assert state_after_cancel["sent_briefs_count"] == 1

            # 3. Core Dev receives real openbao file:line provenance over WebSocket
            with client.websocket_connect("/ws/voice/sess-dev?role=core_dev") as ws_d:
                assert ws_d.receive_json()["type"] == "session.ready"
                ws_d.send_json({"type": "session.start", "tenant_id": "finbank", "stream_chunk_delay_ms": 0})
                assert ws_d.receive_json()["type"] == "session.ready"
                ws_d.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
                ev_d, _ = _drain_turn_messages(ws_d)
                proof_d = next(e for e in ev_d if e.get("type") == "proof.citation")
                assert any("scram.go:" in p for p in proof_d["provenance_dev"])
