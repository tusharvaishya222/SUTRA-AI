"""M2 smoke test: real microphone-style PCM -> /ws/voice -> Gemini Live -> agent audio back.

Opens ONE live session against a locally running backend (SUTRA_ENV=hybrid), streams a
16 kHz mono WAV in real time as if from a microphone, records everything the server sends
back, saves the agent's audio as a 24 kHz WAV, and closes the session.

    backend\\.venv\\Scripts\\python.exe scripts\\live-smoke.py <question_16k.wav> <out_dir>
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import wave
from pathlib import Path

import httpx
import websockets

BACKEND = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000"
CHUNK_MS = 40
REPLY_TIMEOUT_SEC = 25.0
TRAILING_QUIET_SEC = 5.0  # long enough to catch a late, unprompted second model turn


async def main(wav_path: Path, out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    with wave.open(str(wav_path), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        pcm = w.readframes(w.getnframes())

    async with httpx.AsyncClient() as http:
        health = (await http.get(f"{BACKEND}/healthz")).json()
        sess = (await http.post(f"{BACKEND}/api/session", json={"role": "support_engineer"})).json()
    print("health:", health)

    events: list[dict] = []
    audio = bytearray()
    t_first_audio = None
    step = 16000 * 2 * CHUNK_MS // 1000
    async with websockets.connect(f"{WS}/ws/voice/smoke-{int(time.time())}", max_size=None) as ws:
        await ws.send(json.dumps({"type": "auth", "token": sess["token"]}))
        print("ready:", json.loads(await ws.recv()))
        await ws.send(json.dumps({"type": "session.start", "tenant_id": "finbank"}))

        async def reader() -> None:
            nonlocal t_first_audio
            while True:
                msg = await ws.recv()
                if isinstance(msg, bytes):
                    if t_first_audio is None:
                        t_first_audio = time.perf_counter()
                    audio.extend(msg)
                    continue
                ev = json.loads(msg)
                events.append(ev)
                brief = {k: (v if not isinstance(v, str) else v[:140]) for k, v in ev.items()}
                print("event:", json.dumps(brief, ensure_ascii=False))
                if ev["type"] in ("metrics.turn", "session.degraded"):
                    return

        reader_task = asyncio.create_task(reader())
        sent = 0
        for off in range(0, len(pcm), step):  # real-time pacing, like a microphone
            await ws.send(pcm[off : off + step])
            sent += len(pcm[off : off + step])
            await asyncio.sleep(CHUNK_MS / 1000)
        t_end_speech = time.perf_counter()
        silence = bytes(step)
        for _ in range(40):  # 1.6 s of trailing silence so the model detects end of speech
            if reader_task.done():
                break
            await ws.send(silence)
            await asyncio.sleep(CHUNK_MS / 1000)
        try:
            await asyncio.wait_for(reader_task, timeout=REPLY_TIMEOUT_SEC)
        except TimeoutError:
            print("timeout waiting for the turn to complete")
        # Let trailing audio frames arrive briefly, then close the session.
        try:
            while True:
                msg = await asyncio.wait_for(ws.recv(), timeout=TRAILING_QUIET_SEC)
                if isinstance(msg, bytes):
                    audio.extend(msg)
                else:
                    events.append(json.loads(msg))
        except (TimeoutError, websockets.ConnectionClosed):
            pass

    if audio:
        with wave.open(str(out_dir / "gemini_reply_24k.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(bytes(audio))
    summary = {
        "uplink_pcm_bytes": sent,
        "uplink_seconds": round(sent / 32000, 2),
        "downlink_audio_bytes": len(audio),
        "downlink_audio_seconds": round(len(audio) / 48000, 2),
        "first_audio_after_end_of_speech_ms": (
            round((t_first_audio - t_end_speech) * 1000) if t_first_audio else None
        ),
        "user_transcript": " ".join(e["text"] for e in events if e.get("type") == "transcript.final" and e.get("speaker") == "user"),
        "agent_transcript": " ".join(e["text"] for e in events if e.get("type") == "transcript.final" and e.get("speaker") == "agent"),
        "event_types": [e["type"] for e in events],
        "degraded": next((e for e in events if e["type"] == "session.degraded"), None),
    }
    (out_dir / "smoke_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if audio and not summary["degraded"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2]))))
