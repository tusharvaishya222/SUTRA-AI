"""Gemini Live bridge: the model can propose but only the user's own words confirm.

A scripted fake replaces Gemini Live (no network). It drives the *real* SutraToolkit,
ConfirmationGate and mock enterprise services through the same hooks run_live() uses.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.adapters.mock.llm_mock import MockLLMProvider
from app.adapters.mock.voice_mock import MockLiveVoiceProvider
from app.agent.tools import SutraToolkit
from app.api import live_bridge
from app.core.auth import UserContext, issue_session_token
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
MOCK_DIR = REPO_ROOT / "mock-services"

BRIEF_PAYLOAD = {
    "tenant_id": "finbank",
    "recipient_email": "ops-team@finbank.example",
    "product": "PostgreSQL 16",
    "connector": "pg-connector",
    "summary_points": ["scram-sha-256 rotation needs pg-connector v3.9; FinBank runs v3.8."],
    "stage_target_version": "v3.9",
}


def _load_mock_app():
    name = "sutra_mock_services_live_test"
    spec = importlib.util.spec_from_file_location(
        name, MOCK_DIR / "app" / "__init__.py", submodule_search_locations=[str(MOCK_DIR / "app")]
    )
    assert spec and spec.loader
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[name] = pkg
    spec.loader.exec_module(pkg)
    main_spec = importlib.util.spec_from_file_location(f"{name}.main", MOCK_DIR / "app" / "main.py")
    assert main_spec and main_spec.loader
    mod = importlib.util.module_from_spec(main_spec)
    sys.modules[f"{name}.main"] = mod
    main_spec.loader.exec_module(mod)
    return mod.create_app(REPO_ROOT / "fixtures" / "synthetic-enterprise")


def _ev(**kw):
    base = {
        "partial": False,
        "input_transcription": None,
        "output_transcription": None,
        "content": None,
        "interrupted": False,
        "turn_complete": False,
    }
    base.update(kw)
    return SimpleNamespace(**base)


# Minimal gate for bridge-only tests: no client brief is ever on hold for editing.
_NO_HELD_BRIEF = SimpleNamespace(held_brief_id=lambda _session_id: None)


def _say(text: str):
    return _ev(output_transcription=SimpleNamespace(text=text, finished=True))


def _audio():
    blob = SimpleNamespace(data=b"\x00\x01" * 480, mime_type="audio/pcm;rate=24000")
    return _ev(content=SimpleNamespace(parts=[SimpleNamespace(inline_data=blob)]))


class FakeGeminiLive:
    """Stands in for GeminiLiveADKProvider.stream_live_audio()."""

    supports_live_audio = True

    def __init__(self, container, fail: bool = False) -> None:
        self.container = container
        self.fail = fail
        self._fallback = MockLiveVoiceProvider(container)
        self.log: list[dict] = []

    async def process_utterance(self, **kw):
        return await self._fallback.process_utterance(**kw)

    async def handle_ui_decision(self, **kw):
        return await self._fallback.handle_ui_decision(**kw)

    async def stream_live_audio(
        self,
        *,
        session_id,
        user_ctx,
        request_queue,
        tenant_id=None,
        event_sink=None,
        before_execute=None,
    ):
        if self.fail:
            raise PermissionError("Vertex AI credentials not configured")
        kit = SutraToolkit(
            container=self.container,
            user_ctx=user_ctx,
            session_id=session_id,
            event_sink=event_sink,
            before_execute=before_execute,
        )
        action_id = None
        while True:
            req = await request_queue.get()
            if req.close:
                return
            if req.content is None:
                continue  # audio blobs: the fake ignores them
            text = req.content.parts[0].text
            if text == "CockroachDB 24 kerberos_fips rotation FinBank pe milega?":
                connector = "cockroachdb-24-connector"
                lookup = await kit.capability_lookup(
                    "CockroachDB 24", "rotate_password", "kerberos_fips", connector
                )
                assert lookup["status"] == "unverified"
                owner = await kit.find_code_owner(connector)
                prop = await kit.propose_action(
                    "create_rfe_ticket",
                    "finbank",
                    {
                        "product": "CockroachDB 24",
                        "connector": connector,
                        "requested_capability": "kerberos_fips password rotation",
                        "owner_handle": owner["primary_owner"],
                    },
                    "Code owner ko RFE file karun?",
                )
                action_id = prop["action_id"]
                yield _audio()
                yield _say(
                    "Is configuration ka support main verify nahi kar saka. "
                    "Code owner ko RFE file karun?"
                )
                yield _ev(turn_complete=True)
            elif text == "Nahi":
                self.log.append(await kit.execute_confirmed_action(action_id))
                yield _say("Theek hai, RFE file nahi kiya.")
                yield _ev(turn_complete=True)
            elif "chalega" in text:
                await kit.capability_lookup(
                    "PostgreSQL 16", "rotate_password", "scram-sha-256", "pg-connector"
                )
                prop = await kit.propose_action(
                    "send_compat_brief",
                    "finbank",
                    BRIEF_PAYLOAD,
                    "Stage pg-connector v3.9 on FinBank-Staging + email brief?",
                )
                action_id = prop["action_id"]
                # A model that tries to execute without the user's answer must be refused.
                self.log.append(await kit.execute_confirmed_action(action_id))
                yield _audio()
                yield _say("FinBank v3.8 pe hai, v3.9 chahiye. Stage karke brief bhejun?")
                yield _ev(turn_complete=True)
            elif text == "SIMULATE_SPOKEN_HINDI_YES":
                # Gemini transcribed the caller saying "हाँ"; the bridge classifies it.
                yield _ev(input_transcription=SimpleNamespace(text="हाँ", finished=True))
                self.log.append(await kit.execute_confirmed_action(action_id))
                yield _say("हो गया।")
                yield _ev(turn_complete=True)
            elif text == "SIMULATE_SPOKEN_MAYBE":
                yield _ev(
                    input_transcription=SimpleNamespace(
                        text="haan par pehle check karo", finished=True
                    )
                )
                self.log.append(await kit.execute_confirmed_action(action_id))
                yield _ev(turn_complete=True)


@pytest.fixture
async def live_app(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(live_bridge, "CONFIRMATION_WAIT_SEC", 0.3)
    db = tmp_path / "live.db"
    await seed_database(
        db_path=db,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:

        def make(fail: bool = False):
            container = build_container(
                settings=Settings(sutra_env="hybrid", database_url=str(db)),
                db_path=db,
                artifact_dir=tmp_path / "artifacts",
                repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
                http_client=mock_client,
                llm_override=MockLLMProvider(),
            )
            fake = FakeGeminiLive(container, fail=fail)
            container.voice_provider = fake
            return create_app(container=container), fake

        yield make, mock_client


def _url(session: str) -> str:
    token = issue_session_token(
        UserContext(user_id="u-live", role="support_engineer"), Settings().sutra_jwt_secret
    )
    return f"/ws/voice/{session}?token={token}"


def _recv_until(ws, predicate, limit=60):
    seen = []
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("text"):
            data = json.loads(msg["text"])
            seen.append(data)
            if predicate(data):
                return data, seen
        elif msg.get("bytes") is not None:
            seen.append({"type": "audio", "n": len(msg["bytes"])})
    raise AssertionError(f"condition not met; saw {seen}")


@pytest.mark.integration
async def test_live_model_cannot_self_confirm_and_hindi_yes_executes(live_app) -> None:
    make, mock_client = live_app
    app, fake = make()
    with TestClient(app) as client, client.websocket_connect(_url("live-1")) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "session.ready"
        ws.send_json({"type": "session.start", "tenant_id": "finbank"})
        ready2, _ = _recv_until(ws, lambda d: d["type"] == "session.ready")
        assert ready2["voice_mode"] == "gemini_live"

        ws.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
        _, seen = _recv_until(ws, lambda d: d["type"] == "metrics.turn")
        types_seen = [e["type"] for e in seen]
        assert (
            "proof.citation" in types_seen
            and "action.proposal" in types_seen
            and "audio" in types_seen
        )
        proof = next(e for e in seen if e["type"] == "proof.citation")
        assert any("PAM-4821" in c for c in proof["citations"]) and proof["provenance_dev"] == []
        assert fake.log[0]["ok"] is False and fake.log[0]["error"] == "CONFIRMATION_REQUIRED"

        ws.send_json({"type": "text.utterance", "text": "SIMULATE_SPOKEN_HINDI_YES"})
        result, _ = _recv_until(ws, lambda d: d["type"] == "action.result")
        assert result["ok"] is True and result["staged_receipt"]["target_version"] == "v3.9"

    state = (await mock_client.get("/inspection/state")).json()
    assert state["sent_briefs_count"] == 1 and state["staged_packs_count"] == 1


@pytest.mark.integration
async def test_live_conditional_yes_does_not_execute(live_app) -> None:
    make, mock_client = live_app
    app, fake = make()
    with TestClient(app) as client, client.websocket_connect(_url("live-2")) as ws:
        ws.receive_json()
        ws.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
        _recv_until(ws, lambda d: d["type"] == "metrics.turn")
        ws.send_json({"type": "text.utterance", "text": "SIMULATE_SPOKEN_MAYBE"})
        _recv_until(ws, lambda d: d.get("speaker") == "user" and "pehle" in d.get("text", ""))
        ws.send_json({"type": "text.utterance", "text": "SIMULATE_SPOKEN_MAYBE"})
        _recv_until(ws, lambda d: d.get("speaker") == "user" and "pehle" in d.get("text", ""))
    assert all(r["ok"] is False for r in fake.log)
    state = (await mock_client.get("/inspection/state")).json()
    assert state["sent_briefs_count"] == 0 and state["staged_packs_count"] == 0


@pytest.mark.integration
async def test_live_unverified_rfe_decline_leaves_no_ticket(live_app) -> None:
    make, mock_client = live_app
    app, fake = make()
    with TestClient(app) as client, client.websocket_connect(_url("live-unverified")) as ws:
        ws.receive_json()
        ws.send_json({
            "type": "text.utterance",
            "text": "CockroachDB 24 kerberos_fips rotation FinBank pe milega?",
        })
        answer, seen = _recv_until(ws, lambda d: d.get("speaker") == "agent")
        assert "verify nahi kar saka" in answer["text"]
        proposal = next(e for e in seen if e["type"] == "action.proposal")
        assert proposal["action_type"] == "create_rfe_ticket"

        ws.send_json({"type": "text.utterance", "text": "Nahi"})
        cancelled, _ = _recv_until(ws, lambda d: d.get("status") == "cancelled")
        assert cancelled["action_id"] == proposal["action_id"]
        _recv_until(ws, lambda d: d.get("speaker") == "agent")

    assert fake.log and fake.log[-1]["ok"] is False
    state = (await mock_client.get("/inspection/state")).json()
    assert state["rfe_tickets_count"] == 0


@pytest.mark.integration
async def test_live_failure_degrades_to_text_engine(live_app) -> None:
    make, _ = live_app
    app, _ = make(fail=True)
    with TestClient(app) as client, client.websocket_connect(_url("live-3")) as ws:
        ws.receive_json()
        ws.send_json({"type": "session.start", "tenant_id": "finbank"})
        ws.send_json({"type": "text.utterance", "text": "hello"})
        degraded, _ = _recv_until(ws, lambda d: d["type"] == "session.degraded")
        assert degraded["fallback"] == "text"
        ws.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
        agent, _ = _recv_until(ws, lambda d: d.get("speaker") == "agent")
        assert "v3.9" in agent["text"]


class CountingLive(FakeGeminiLive):
    """Counts how many Gemini Live sessions were opened."""

    opened = 0

    async def stream_live_audio(self, **kw):
        CountingLive.opened += 1
        async for ev in super().stream_live_audio(**kw):
            yield ev


def _counting_app(make):
    app, fake = make()
    counting = CountingLive(fake.container)
    fake.container.voice_provider = counting
    CountingLive.opened = 0
    return app


@pytest.mark.integration
async def test_connect_start_and_silence_never_open_live(live_app) -> None:
    make, _ = live_app
    app = _counting_app(make)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        for i in range(3):  # reconnect loop
            with client.websocket_connect(_url(f"idle-{i}")) as ws:
                ws.receive_json()
                ws.send_json({"type": "session.start", "tenant_id": "finbank"})
                ready = ws.receive_json()
                assert ready["voice_mode"] == "gemini_live"
                ws.send_bytes(bytes(1280))  # 40 ms of silence
                ws.send_bytes(bytes(1280))
        with (
            client.websocket_connect("/ws/voice/bad?token=not-a-token") as ws,
            pytest.raises(WebSocketDisconnect),
        ):
            ws.receive_json()
    assert CountingLive.opened == 0


@pytest.mark.integration
async def test_voiced_audio_opens_live_once_and_budget_is_enforced(live_app, monkeypatch) -> None:
    import math
    import struct

    make, _ = live_app
    app = _counting_app(make)
    container = app.state.container
    monkeypatch.setattr(container.settings, "max_live_sessions_per_user", 1)
    tone = struct.pack(
        "<640h", *(int(8000 * math.sin(2 * math.pi * 440 * n / 16000)) for n in range(640))
    )
    with TestClient(app) as client:
        with client.websocket_connect(_url("voiced-1")) as ws:
            ws.receive_json()
            for _ in range(5):
                ws.send_bytes(tone)
            ws.send_json({"type": "session.start", "tenant_id": "finbank"})
            ws.receive_json()
        with client.websocket_connect(_url("voiced-2")) as ws:
            ws.receive_json()
            ws.send_bytes(tone)
            degraded, _ = _recv_until(ws, lambda d: d["type"] == "session.degraded")
            assert degraded["reason"] == "live_session_budget_exhausted"
    assert CountingLive.opened == 1


@pytest.mark.integration
async def test_close_is_bounded_when_live_stream_swallows_cancel(monkeypatch) -> None:
    """ADK's run_live can swallow one CancelledError; close() must still end the session."""
    import asyncio
    import time
    from types import SimpleNamespace

    import app.api.live_bridge as lb
    from app.core.auth import UserContext

    monkeypatch.setattr(lb, "CLOSE_GRACE_SEC", 0.2)
    stopped = asyncio.Event()

    class StubbornProvider:
        supports_live_audio = True

        async def stream_live_audio(self, **_kwargs):
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                pass  # swallowed, as ADK does while awaiting its sender task
            try:
                await asyncio.sleep(3600)
            finally:
                stopped.set()
            yield None  # pragma: no cover

    class NullWS:
        async def send_json(self, _data):
            return None

        async def send_bytes(self, _data):
            return None

    container = SimpleNamespace(
        voice_provider=StubbornProvider(),
        settings=SimpleNamespace(max_voice_session_sec=3600),
        confirmation_gate=_NO_HELD_BRIEF,
    )
    bridge = lb.LiveVoiceBridge(
        container=container,
        websocket=NullWS(),
        session_id="stubborn",
        user_ctx=UserContext(user_id="u1", role="support_engineer"),
        tenant_id="finbank",
    )
    bridge.start()
    await asyncio.sleep(0.05)
    t0 = time.perf_counter()
    await bridge.close()
    assert time.perf_counter() - t0 < 2.0
    await asyncio.sleep(0)  # let the watchdog process its cancellation
    assert stopped.is_set() and bridge._task.done() and bridge._watchdog.done()


def _tool_call(cid: str, name: str):
    fc = SimpleNamespace(id=cid, name=name, args={})
    return _ev(content=SimpleNamespace(parts=[SimpleNamespace(function_call=fc)]))


def _tool_result(cid: str, name: str):
    fr = SimpleNamespace(id=cid, name=name, response={"ok": True})
    return _ev(content=SimpleNamespace(parts=[SimpleNamespace(function_response=fr)]))


class _RecordingWS:
    def __init__(self) -> None:
        self.json: list[dict] = []
        self.audio_frames = 0

    async def send_json(self, data):
        self.json.append(data)

    async def send_bytes(self, _data):
        self.audio_frames += 1

    def agent_lines(self) -> list[str]:
        return [e["text"] for e in self.json if e.get("speaker") == "agent"]


def _bare_bridge(monkeypatch) -> tuple[live_bridge.LiveVoiceBridge, _RecordingWS]:
    from app.core.auth import UserContext

    async def no_dlp(text, *_a, **_k):
        return SimpleNamespace(sanitized_text=text)

    async def no_metrics(self):
        return None

    monkeypatch.setattr(live_bridge, "enforce_dlp", no_dlp)
    monkeypatch.setattr(live_bridge.LiveVoiceBridge, "_finish_turn_metrics", no_metrics)
    ws = _RecordingWS()
    bridge = live_bridge.LiveVoiceBridge(
        container=SimpleNamespace(
            settings=SimpleNamespace(max_voice_session_sec=60),
            store=None,
            confirmation_gate=_NO_HELD_BRIEF,
        ),
        websocket=ws,
        session_id="answer-once",
        user_ctx=UserContext(user_id="u1", role="support_engineer"),
        tenant_id="finbank",
    )
    return bridge, ws


@pytest.mark.integration
async def test_late_tool_results_do_not_make_the_model_answer_twice(monkeypatch) -> None:
    """Reproduces the M2 smoke: tools -> answer -> unprompted extra turn (must be muted)."""
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("FinBank pe PG 16 scram-sha-256 chalega?")
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _tool_call("c2", "tenant_pack_check"),
        _ev(turn_complete=True),
        _tool_result("c1", "capability_lookup"),
        _tool_result("c2", "tenant_pack_check"),
        _audio(),
        _say("v3.9 chahiye. Stage karun?"),
        _ev(turn_complete=True),
        _audio(),  # the unprompted second turn
        _say("v3.9 chahiye. Stage karun?"),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)
    assert ws.audio_frames == 1
    assert ws.agent_lines() == ["v3.9 chahiye. Stage karun?"]

    # The user's next input re-opens the floor.
    await bridge.push_text("nahi")
    await bridge.handle_event(_audio())
    await bridge.handle_event(_say("Theek hai, kuch nahi karta."))
    assert ws.audio_frames == 2
    assert ws.agent_lines()[-1] == "Theek hai, kuch nahi karta."


@pytest.mark.integration
@pytest.mark.parametrize("stop_with_button", [True, False], ids=["button", "speech"])
async def test_late_interrupted_turn_does_not_mute_scram_answer(monkeypatch, stop_with_button) -> None:
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("PG 16 md5_tls rotation chalega?")
    await bridge.handle_event(_long_audio(5.0))
    if stop_with_button:
        await bridge.user_stop()
    else:
        for _ in range(live_bridge.BARGE_IN_VOICED_FRAMES):
            await bridge.push_audio(_voiced_frame())
    await bridge.push_text("Ruko—auth scram-sha-256 hai!")
    for ev in (
        _say("MD5/TLS is supported."),
        _audio(),
        _ev(turn_complete=True),
        _tool_call("lookup", "capability_lookup"),
        _ev(turn_complete=True),
        _tool_result("lookup", "capability_lookup"),
        _tool_call("brief", "propose_action"),
        _ev(turn_complete=True),
        _tool_result("brief", "propose_action"),
        _audio(),
        _say("SCRAM-SHA-256 ke liye v3.9 chahiye. Compatibility brief bhej dun?"),
        _ev(turn_complete=True),
        _audio(),
        _say("I already answered."),
    ):
        await bridge.handle_event(ev)
    assert ws.audio_frames == 2
    assert ws.agent_lines() == [
        "SCRAM-SHA-256 ke liye v3.9 chahiye. Compatibility brief bhej dun?"
    ]


@pytest.mark.integration
async def test_unspoken_meta_comment_is_not_shown_or_counted_as_an_answer(monkeypatch) -> None:
    """7-case run: Gemini replied to late tool results with an HTML-style note."""
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("AcmeBank pe InfluxDB 2 bearer token v2 rotation chalega?")
    await bridge.handle_event(_say("<!-- No response required, waiting for user input. -->"))
    await bridge.handle_event(_ev(turn_complete=True))
    assert ws.agent_lines() == []
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _ev(turn_complete=True),
        _tool_result("c1", "capability_lookup"),
        _audio(),
        _say("Haan, AcmeBank v3.9 pe hai. <!-- grounded -->Chalega."),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)
    assert ws.audio_frames == 1
    assert ws.agent_lines() == ["Haan, AcmeBank v3.9 pe hai. Chalega."]


@pytest.mark.integration
async def test_filler_before_a_tool_call_does_not_mute_the_real_answer(monkeypatch) -> None:
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("PG 16 chalega?")
    for ev in (
        _audio(),
        _say("Ek second, check karta hoon."),
        _tool_call("c1", "capability_lookup"),
        _ev(turn_complete=True),
        _tool_result("c1", "capability_lookup"),
        _audio(),
        _say("Haan, v3.9 pe chalega."),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)
    assert ws.audio_frames == 2
    assert ws.agent_lines() == ["Ek second, check karta hoon.", "Haan, v3.9 pe chalega."]


@pytest.mark.integration
async def test_voiced_mic_audio_reopens_the_floor(monkeypatch) -> None:
    import numpy as np

    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("PG 16 chalega?")
    for ev in (_audio(), _say("Haan."), _ev(turn_complete=True), _audio()):
        await bridge.handle_event(ev)
    assert ws.audio_frames == 1
    tone = (np.sin(np.arange(640) / 3.0) * 8000).astype("<i2").tobytes()
    await bridge.push_audio(tone)
    # Gemini ends the muted extra turn when the caller speaks; its answer comes after.
    await bridge.handle_event(_ev(interrupted=True))
    await bridge.handle_event(_audio())
    assert ws.audio_frames == 2


@pytest.mark.integration
@pytest.mark.parametrize("boundary", ["interrupted", "turn_complete"])
async def test_muted_extra_turn_does_not_bleed_into_the_next_answer(monkeypatch, boundary) -> None:
    """13 Dec live run, case 6: after the Valkey answer Gemini started an English aside (muted).
    The InfluxDB question then unmuted it, so its tail played as the 'answer' and, counted as
    answered, muted the real InfluxDB reply. The tail must be dropped instead."""
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("IndusPay Valkey users ke passwords rotate ho jayenge?")
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _ev(turn_complete=True),
        _tool_result("c1", "capability_lookup"),
        _audio(),
        _say("Haan, IndusPay v3.8 pe ho jayega."),
        _ev(turn_complete=True),
        _audio(),  # unprompted extra turn starts: muted
    ):
        await bridge.handle_event(ev)

    await bridge.push_text("AcmeBank InfluxDB ke access tokens badal sakte hain?")
    for ev in (
        _say("Current valkey-connector v3.8 is verified for Valkey 7."),  # stale tail
        _audio(),
        _ev(**{boundary: True}),
        _tool_call("c2", "capability_lookup"),
        _ev(turn_complete=True),
        _tool_result("c2", "capability_lookup"),
        _audio(),
        _say("Haan, AcmeBank v3.9 pe hai, tokens badal sakte hain."),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)

    assert ws.agent_lines() == [
        "Haan, IndusPay v3.8 pe ho jayega.",
        "Haan, AcmeBank v3.9 pe hai, tokens badal sakte hain.",
    ]
    assert ws.audio_frames == 2


def _long_audio(seconds: float):
    blob = SimpleNamespace(data=bytes(int(48000 * seconds)), mime_type="audio/pcm;rate=24000")
    return _ev(content=SimpleNamespace(parts=[SimpleNamespace(inline_data=blob)]))


def _voiced_frame() -> bytes:
    import numpy as np

    return (np.sin(np.arange(640) / 3.0) * 8000).astype("<i2").tobytes()


def _barge_events(ws: _RecordingWS) -> list[dict]:
    return [e for e in ws.json if e.get("type") == "agent.barge_in"]


@pytest.mark.integration
async def test_speaking_over_buffered_answer_flushes_playback_and_is_measured(monkeypatch) -> None:
    """Gemini may finish generating long before the caller finishes hearing it; the server
    must flush on the caller's speech itself, debounced, and report the measured delay."""
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("PG 16 chalega?")
    await bridge.handle_event(_long_audio(5.0))  # still generating: no turn_complete yet

    await bridge.push_audio(_voiced_frame())
    await bridge.push_audio(_voiced_frame())
    assert _barge_events(ws) == []  # two frames (80 ms) are not enough: debounced
    await bridge.push_audio(_voiced_frame())
    [barge] = _barge_events(ws)
    assert barge["source"] == "speech" and barge["barge_in_cancel_ms"] >= 1

    # The rest of the interrupted turn is dropped, until Gemini acknowledges the interruption.
    frames = ws.audio_frames
    await bridge.handle_event(_long_audio(1.0))
    await bridge.handle_event(_say("...aur v3.9 mein"))
    assert ws.audio_frames == frames and "...aur v3.9 mein" not in ws.agent_lines()
    await bridge.handle_event(_ev(interrupted=True))
    await bridge.handle_event(_audio())
    assert ws.audio_frames == frames + 1


@pytest.mark.integration
async def test_speech_without_agent_playback_is_not_a_barge_in(monkeypatch) -> None:
    bridge, ws = _bare_bridge(monkeypatch)
    for _ in range(5):
        await bridge.push_audio(_voiced_frame())
    assert _barge_events(ws) == []


@pytest.mark.integration
async def test_short_new_question_closes_the_pending_card(live_app) -> None:
    """A new question, even a short one, drops the pending action so its card closes."""
    make, mock_client = live_app
    app, fake = make()
    with TestClient(app) as client, client.websocket_connect(_url("live-newq")) as ws:
        ws.receive_json()
        ws.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
        _recv_until(ws, lambda d: d["type"] == "action.proposal")
        ws.send_json({"type": "text.utterance", "text": "AcmeBank pe chalega?"})
        voided, _ = _recv_until(ws, lambda d: d["type"] == "action.result")
        assert voided["ok"] is False and voided["status"] == "superseded"
        ws.send_json({"type": "text.utterance", "text": "SIMULATE_SPOKEN_HINDI_YES"})
        _recv_until(ws, lambda d: d.get("speaker") == "user")
    assert all(r["ok"] is False for r in fake.log)
    state = (await mock_client.get("/inspection/state")).json()
    assert state["staged_packs_count"] == 0 and state["sent_briefs_count"] == 0


@pytest.mark.integration
async def test_ruko_button_voids_pending_proposal_and_haan_cannot_execute(live_app) -> None:
    make, mock_client = live_app
    app, fake = make()
    with TestClient(app) as client, client.websocket_connect(_url("live-ruko")) as ws:
        ws.receive_json()
        ws.send_json({"type": "text.utterance", "text": "PG 16 scram-sha-256 chalega?"})
        _recv_until(ws, lambda d: d["type"] == "action.proposal")
        ws.send_json({"type": "audio.vad_speech_start"})  # the Ruko button
        voided, seen = _recv_until(ws, lambda d: d["type"] == "action.result")
        assert voided["ok"] is False and voided["status"] == "superseded"
        assert any(e["type"] == "agent.barge_in" and e.get("source") == "button" for e in seen)
        ws.send_json({"type": "text.utterance", "text": "SIMULATE_SPOKEN_HINDI_YES"})
        # Live transcripts are shown in Latin script, so "हो गया।" reads "ho gaya.".
        _recv_until(ws, lambda d: d.get("speaker") == "agent" and d.get("text") == "ho gaya.")
    assert fake.log[-1]["ok"] is False
    state = (await mock_client.get("/inspection/state")).json()
    assert state["staged_packs_count"] == 0 and state["sent_briefs_count"] == 0


@pytest.mark.integration
async def test_short_sound_over_the_answer_does_not_restart_the_latency_clock(monkeypatch) -> None:
    """Rehearsal artifact: TTFA values of 8-29 ms came from a cough during an answer."""
    bridge, _ws = _bare_bridge(monkeypatch)
    await bridge.push_text("PG 16 chalega?")
    await bridge.handle_event(_long_audio(5.0))  # agent audible for ~5 s
    t_before = bridge._turn_t0
    await bridge.push_audio(_voiced_frame())  # one short sound: not a barge-in
    assert bridge._turn_t0 == t_before
    await bridge.push_audio(_voiced_frame())
    await bridge.push_audio(_voiced_frame())  # third frame: a real barge-in
    assert bridge._turn_t0 is not None and bridge._turn_t0 != t_before


@pytest.mark.integration
async def test_idle_live_session_is_closed_before_the_hard_limit(monkeypatch) -> None:
    """A forgotten tab streams silent mic audio; the session must not live for 300 s."""
    bridge, ws = _bare_bridge(monkeypatch)
    bridge.container.settings.max_voice_session_sec = 60
    bridge.container.settings.live_idle_sec = 1
    bridge._task = asyncio.create_task(asyncio.sleep(3600))  # stands in for run_live
    t0 = time.monotonic()
    await asyncio.wait_for(bridge._enforce_time_limit(), timeout=10)
    assert time.monotonic() - t0 < 5
    assert bridge._task.done() and not bridge.alive
    reasons = [e.get("reason") for e in ws.json if e.get("type") == "session.degraded"]
    assert reasons == ["idle_timeout"]


@pytest.mark.integration
async def test_user_activity_keeps_the_live_session_open(monkeypatch) -> None:
    bridge, ws = _bare_bridge(monkeypatch)
    bridge.container.settings.max_voice_session_sec = 60
    bridge.container.settings.live_idle_sec = 1
    bridge._task = asyncio.create_task(asyncio.sleep(3600))
    watchdog = asyncio.create_task(bridge._enforce_time_limit())
    for _ in range(4):
        await asyncio.sleep(0.5)
        bridge._new_user_input()
    assert not watchdog.done() and bridge.alive
    await asyncio.wait_for(watchdog, timeout=10)  # then idle -> closed
    assert [e.get("reason") for e in ws.json if e.get("type") == "session.degraded"] == [
        "idle_timeout"
    ]


@pytest.mark.integration
async def test_speech_before_a_tool_result_is_held_back(monkeypatch) -> None:
    """Live AcmeBank step (rev 00016): Gemini repeated a lookup and said "Still waiting on
    that result." before the result came back. Only the real answer may reach the caller."""
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.push_text("PG 16 scram-sha-256 rotation AcmeBank pe chalega?")
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _tool_call("c2", "tenant_pack_check"),
        _ev(turn_complete=True),
        _tool_result("c1", "capability_lookup"),
        _tool_result("c2", "tenant_pack_check"),
        _tool_call("c3", "capability_lookup"),
        _audio(),
        _say("Still waiting on that result."),
        _ev(turn_complete=True),
        _tool_result("c3", "capability_lookup"),
        _audio(),
        _say("Haan, AcmeBank v3.9 par hai, chalega."),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)
    assert ws.audio_frames == 1
    assert ws.agent_lines() == ["Haan, AcmeBank v3.9 par hai, chalega."]


@pytest.mark.integration
async def test_a_lost_tool_result_cannot_mute_the_session(monkeypatch) -> None:
    bridge, ws = _bare_bridge(monkeypatch)
    monkeypatch.setattr(live_bridge, "TOOL_SPEECH_HOLD_SEC", 0.0)
    await bridge.push_text("PG 16 chalega?")
    await bridge.handle_event(_tool_call("c1", "capability_lookup"))  # response never arrives
    await bridge.handle_event(_audio())
    await bridge.handle_event(_say("Haan, v3.9 pe chalega."))
    assert ws.audio_frames == 1
    assert ws.agent_lines() == ["Haan, v3.9 pe chalega."]


class _NoteQueue:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def send_content(self, content) -> None:
        self.texts.append(content.parts[0].text)

    def close(self) -> None:
        pass


@pytest.mark.integration
async def test_model_silent_after_tool_results_is_nudged_once(monkeypatch) -> None:
    bridge, _ws = _bare_bridge(monkeypatch)
    monkeypatch.setattr(live_bridge, "STALL_NUDGE_SEC", 0.0)
    bridge.queue = _NoteQueue()
    await bridge.push_text("PG 16 scram-sha-256 rotation AcmeBank pe chalega?")
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _ev(turn_complete=True),
        _tool_result("c1", "capability_lookup"),
    ):
        await bridge.handle_event(ev)
    await bridge._maybe_nudge()
    await bridge._maybe_nudge()
    notes = [t for t in bridge.queue.texts if "Answer the user's last question" in t]
    assert len(notes) == 1
    assert "Hinglish" in notes[0]


@pytest.mark.integration
async def test_model_that_answers_after_tool_results_is_not_nudged(monkeypatch) -> None:
    bridge, _ws = _bare_bridge(monkeypatch)
    monkeypatch.setattr(live_bridge, "STALL_NUDGE_SEC", 0.0)
    bridge.queue = _NoteQueue()
    await bridge.push_text("PG 16 chalega?")
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _ev(turn_complete=True),
        _tool_result("c1", "capability_lookup"),
        _audio(),
        _say("Haan, v3.9 pe chalega."),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)
    await bridge._maybe_nudge()
    assert not [t for t in bridge.queue.texts if "Answer the user's last question" in t]


def _unverified_result(cid: str):
    fr = SimpleNamespace(id=cid, name="capability_lookup", response={"status": "unverified"})
    return _ev(content=SimpleNamespace(parts=[SimpleNamespace(function_response=fr)]))


@pytest.mark.integration
async def test_rfe_offered_out_loud_without_a_card_is_filed_after_one_note(monkeypatch) -> None:
    """Live CockroachDB step (rev 00017): Gemini said "Code owner ko RFE file karun?" but
    never called propose_action, so there was no card to approve."""
    bridge, _ws = _bare_bridge(monkeypatch)
    monkeypatch.setattr(live_bridge, "RFE_NUDGE_SEC", 0.0)
    bridge.queue = _NoteQueue()
    await bridge.push_text("CockroachDB 24 kerberos_fips rotation FinBank pe milega?")
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _ev(turn_complete=True),
        _unverified_result("c1"),
        _audio(),
        _say("Na code hai na release note. Code owner ko RFE file karun?"),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)
    await bridge._maybe_nudge()
    await bridge._maybe_nudge()
    notes = [t for t in bridge.queue.texts if "create_rfe_ticket" in t]
    assert len(notes) == 1
    assert "Is configuration ka support main verify nahi kar saka." in notes[0]
    assert 'ask "Code owner ko RFE file karun?" and wait for confirmation' in notes[0]


@pytest.mark.integration
async def test_rfe_filed_with_propose_action_gets_no_note(monkeypatch) -> None:
    bridge, _ws = _bare_bridge(monkeypatch)
    monkeypatch.setattr(live_bridge, "RFE_NUDGE_SEC", 0.0)
    bridge.queue = _NoteQueue()
    await bridge.push_text("CockroachDB 24 kerberos_fips rotation FinBank pe milega?")
    for ev in (
        _tool_call("c1", "capability_lookup"),
        _ev(turn_complete=True),
        _unverified_result("c1"),
        _tool_call("c2", "propose_action"),
        _ev(turn_complete=True),
        _tool_result("c2", "propose_action"),
        _audio(),
        _say("Code owner ko RFE file karun?"),
        _ev(turn_complete=True),
    ):
        await bridge.handle_event(ev)
    await bridge._maybe_nudge()
    assert not [t for t in bridge.queue.texts if "create_rfe_ticket" in t]


@pytest.mark.integration
async def test_turn_latency_breakdown_reports_transcript_tools_and_first_audio(monkeypatch) -> None:
    """Plan item 3a: each voiced turn reports where its time to first audio went."""
    bridge, _ws = _bare_bridge(monkeypatch)
    bridge.container.settings.live_silence_duration_ms = 600
    bridge._start_turn_clock()  # the caller's last voiced frame
    await bridge.handle_event(_ev(input_transcription=SimpleNamespace(text="PG 16 chalega?", finished=False), partial=True))
    await bridge.handle_event(_tool_call("c1", "capability_lookup"))
    await bridge.handle_event(_tool_result("c1", "capability_lookup"))
    await bridge.handle_event(_tool_call("c2", "tenant_pack_check"))
    await bridge.handle_event(_tool_result("c2", "tenant_pack_check"))
    await bridge.handle_event(_audio())

    b = bridge._turn_breakdown()
    assert b["silence_window_ms"] == 600
    assert b["first_transcript_ms"] is not None
    assert [t["name"] for t in b["tools"]] == ["capability_lookup", "tenant_pack_check"]
    assert all(t["end_ms"] is not None and t["duration_ms"] >= 0 for t in b["tools"])
    assert b["tool_ms_total"] == sum(t["duration_ms"] for t in b["tools"])
    assert b["first_audio_ms"] is not None and b["first_audio_ms"] >= b["tools"][-1]["end_ms"]

    # A new voiced turn starts a fresh breakdown.
    bridge._start_turn_clock()
    fresh = bridge._turn_breakdown()
    assert fresh["tools"] == [] and fresh["first_transcript_ms"] is None


# 13 Dec voice recording: the recogniser spelled the caller's Hinglish in Devanagari and the
# transcript showed it in Hindi script, e.g. "Finbank के Oracle में कुछ अकाउंट्स के पासवर्ड्स".
_DEVANAGARI_CALLER = (
    "Finbank के Oracle में कुछ अकाउंट्स के पासवर्ड्स वॉल्ट से मैच नहीं कर रहे, "
    "ये उनके pluggable databases पे है।"
)


@pytest.mark.integration
async def test_caller_transcript_in_devanagari_is_shown_in_latin_hinglish(monkeypatch) -> None:
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.handle_event(
        _ev(input_transcription=SimpleNamespace(text=_DEVANAGARI_CALLER, finished=True))
    )
    shown = [e["text"] for e in ws.json if e.get("speaker") == "user"]
    assert len(shown) == 1
    assert not any("ऀ" <= ch <= "ॿ" for ch in shown[0])
    for word in ("Finbank", "Oracle", "ke", "mein", "kuch", "passwords", "match", "nahi", "pluggable"):
        assert word in shown[0]


@pytest.mark.integration
async def test_agent_transcript_slip_into_devanagari_is_shown_in_latin(monkeypatch) -> None:
    """13 Dec typed run 3: Sutra's own transcript read "v3.8 है" for a reply spoken in Hinglish."""
    bridge, ws = _bare_bridge(monkeypatch)
    await bridge.handle_event(_say("FinBank ka current oracle-connector version v3.8 है, aur v3.9 chahiye."))
    line = ws.agent_lines()[-1]
    assert not any("ऀ" <= ch <= "ॿ" for ch in line)
    assert "v3.8 hai" in line and "v3.9 chahiye" in line


@pytest.mark.integration
async def test_latin_transcripts_are_shown_unchanged(monkeypatch) -> None:
    bridge, ws = _bare_bridge(monkeypatch)
    text = "Ruko, bas itna batao: FinBank abhi kis version pe hai?"
    await bridge.handle_event(_ev(input_transcription=SimpleNamespace(text=text, finished=True)))
    assert [e["text"] for e in ws.json if e.get("speaker") == "user"] == [text]
