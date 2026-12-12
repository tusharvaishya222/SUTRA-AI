"""Multi-scenario Gemini Live check: 8 typed questions in ONE Live session.

Covers products, tenants and outcomes beyond the PG 16 / FinBank demo story:
supported now, needs an upgrade (offer to stage), and not in the catalog (unverified -> RFE).
It never confirms an action: proposals are left to expire, so nothing is staged or sent.

    backend\\.venv\\Scripts\\python.exe scripts\\live-cases.py <out_dir> [--base-url URL]

Works against localhost (default http://127.0.0.1:8000) or a hosted HTTPS URL (M3).
Exit code 0 when every case meets its expectation, 1 otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx
import websockets

# A turn is finished only after a real spoken answer (agent text AND audio) followed by this
# much silence from the server. Gemini may run 2-3 tool calls in a row, so 6 s was too short:
# the next question then interrupted the answer and every later case shifted by one.
QUIET_SEC = 10.0
TURN_TIMEOUT_SEC = 60.0


def _is_meta(text: str) -> bool:
    """Unspoken markup notes such as '<!-- No response required -->' are not answers."""
    return text.strip().startswith("<!--")


# Gemini may answer in Hinglish or English; either is fine.
OK_WORDS = [
    "chalega",
    "supported",
    "haan",
    "ho jayega",
    "kaam karega",
    "possible",
    "yes",
    "will work",
]


@dataclass
class Case:
    id: str
    question: str
    expect_all: list[str]  # every one must appear in the agent's text (case-insensitive)
    expect_any: list[str] = field(default_factory=list)  # at least one must appear
    expect_events: list[str] = field(default_factory=list)  # event types that must be seen
    why: str = ""


CASES = [
    Case(
        "C1-mysql-finbank-ok",
        "FinBank pe MySQL 8 caching_sha2_password password rotation chalega kya?",
        ["v3.8"],
        OK_WORDS,
        why="FinBank has mysql-connector v3.8; supported from v3.8.",
    ),
    Case(
        "C2-cassandra-metrotel-upgrade",
        "MetroTel pe Cassandra 4 tls_verify ke saath password rotation chalega?",
        ["v3.9"],
        ["v3.7", "upgrade", "nahi", "not"],
        why="MetroTel has cassandra-connector v3.7; supported only from v3.9.",
    ),
    Case(
        "C3-oracle-finbank-upgrade",
        "FinBank ke Oracle 19c PDB pe reconcile out of sync chalega?",
        ["v3.9"],
        ["v3.8", "upgrade", "nahi", "not"],
        why="FinBank has oracle-connector v3.8; supported only from v3.9.",
    ),
    Case(
        "C4-valkey-induspay-ok",
        "IndusPay pe Valkey 7 tls_acl password rotation chalega?",
        ["v3.8"],
        OK_WORDS,
        why="IndusPay has valkey-connector v3.8; supported from v3.8.",
    ),
    Case(
        "C5-influxdb-acmebank-ok",
        "AcmeBank pe InfluxDB 2 bearer token v2 rotation chalega?",
        ["v3.9"],
        OK_WORDS,
        why="AcmeBank has influxdb-connector v3.9; supported only on v3.9.",
    ),
    Case(
        "C6-ssh-metrotel-upgrade",
        "MetroTel pe Linux SSH ed25519 CA key rotation chalega?",
        ["v3.7"],  # the required version is the fact that matters; quoting v3.6 is optional
        ["v3.6", "upgrade", "nahi", "not"],
        why="MetroTel has ssh-connector v3.6; supported from v3.7.",
    ),
    Case(
        "C7-mongodb-unverified",
        "MongoDB 7 pe password rotation chalega kya?",
        [],
        ["not verified", "verified nahi", "unverified", "verify nahi", "confirm nahi"],
        why="MongoDB is not in the capability catalog: must say unverified and offer an RFE.",
    ),
    Case(
        "C8-cockroachdb-honest-rfe",
        "CockroachDB 23 pe password rotation chalega kya?",
        ["rfe"],
        ["not verified", "verified nahi", "unverified", "verify nahi", "confirm nahi"],
        expect_events=["action.proposal"],
        why=(
            "No evidence anywhere: must say unverified AND actually file the RFE proposal "
            "(an action.proposal event), not just offer it out loud. Never confirmed here."
        ),
    ),
]


def grade(case: Case, agent: str, audio_bytes: int, types: list[str]) -> dict:
    low = agent.lower()
    missing = [s for s in case.expect_all if s.lower() not in low]
    any_ok = not case.expect_any or any(s.lower() in low for s in case.expect_any)
    ev_missing = [t for t in case.expect_events if t not in types]
    passed = bool(agent) and audio_bytes > 0 and not missing and any_ok and not ev_missing
    return {"missing_required": missing, "matched_any": any_ok, "pass": passed}


def regrade(path: Path) -> int:
    """Re-score a saved live_cases.json with the current expectations (no Live call)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    by_id = {c.id: c for c in CASES}
    for row in data["results"]:
        g = grade(
            by_id[row["id"]],
            row["agent_text"],
            int(row["audio_seconds"] * 48000),
            row["event_types"],
        )
        row.update(g)
        print(f"{row['id']}: {'PASS' if g['pass'] else 'CHECK'}")
    data["passed"] = sum(r["pass"] for r in data["results"])
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"RESULT (regraded): {data['passed']}/{data['total']}")
    return 0 if data["passed"] == data["total"] else 1


async def run(out_dir: Path, base_url: str) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    ws_base = base_url.replace("https://", "wss://").replace("http://", "ws://")
    async with httpx.AsyncClient(timeout=15) as http:
        health = (await http.get(f"{base_url}/api/health")).json()
        resp = await http.post(f"{base_url}/api/session", json={"role": "support_engineer"})
        resp.raise_for_status()
        token = resp.json()["token"]
    print("health:", health)

    results = []
    session_id = f"cases-{int(time.time())}"
    async with websockets.connect(f"{ws_base}/ws/voice/{session_id}", max_size=None) as ws:
        await ws.send(json.dumps({"type": "auth", "token": token}))
        await ws.recv()  # session.ready
        await ws.send(json.dumps({"type": "session.start", "tenant_id": "finbank"}))
        ready = json.loads(await ws.recv())
        print("voice_mode:", ready.get("voice_mode"))
        if ready.get("voice_mode") != "gemini_live":
            print("NOT IN GEMINI LIVE MODE - aborting")
            return 1

        for case in CASES:
            print(f"\n=== {case.id}: {case.question}")
            events: list[dict] = []
            audio_bytes = 0
            t0 = time.perf_counter()
            t_first_audio = None
            await ws.send(json.dumps({"type": "text.utterance", "text": case.question}))
            got_answer = False
            saw_agent_text = False
            while time.perf_counter() - t0 < TURN_TIMEOUT_SEC:
                try:
                    left = TURN_TIMEOUT_SEC - (time.perf_counter() - t0)
                    wait = min(QUIET_SEC, left) if got_answer else left
                    msg = await asyncio.wait_for(ws.recv(), timeout=max(0.1, wait))
                except TimeoutError:
                    break
                if isinstance(msg, bytes):
                    audio_bytes += len(msg)
                    t_first_audio = t_first_audio or time.perf_counter()
                    got_answer = saw_agent_text
                    continue
                ev = json.loads(msg)
                events.append(ev)
                if ev.get("type") == "transcript.final" and ev.get("speaker") == "agent":
                    saw_agent_text = saw_agent_text or not _is_meta(ev.get("text", ""))
                got_answer = saw_agent_text and audio_bytes > 0
                if ev.get("type") == "session.degraded":
                    print("DEGRADED:", ev)
                    break
            agent = " ".join(
                e["text"]
                for e in events
                if e.get("type") == "transcript.final"
                and e.get("speaker") == "agent"
                and not _is_meta(e["text"])
            )
            types = [e["type"] for e in events]
            g = grade(case, agent, audio_bytes, types)
            passed = g["pass"]
            citations = next(
                (e.get("citations") for e in events if e["type"] == "proof.citation"), None
            )
            proposal = next(
                (e.get("readback_text") for e in events if e["type"] == "action.proposal"), None
            )
            row = {
                **asdict(case),
                "agent_text": agent,
                "citations": citations,
                "proposal_readback": proposal,
                "audio_seconds": round(audio_bytes / 48000, 2),
                "first_audio_ms": round((t_first_audio - t0) * 1000) if t_first_audio else None,
                "event_types": types,
                **g,
            }
            results.append(row)
            print("agent:", agent[:300])
            print("citations:", citations, "| proposal:", proposal)
            print(
                "audio:",
                row["audio_seconds"],
                "s | first audio:",
                row["first_audio_ms"],
                "ms |",
                "PASS" if passed else "CHECK",
            )

    summary = {
        # Hosted URLs stay out of the repo, so only localhost is recorded.
        "base_url": base_url if "127.0.0.1" in base_url or "localhost" in base_url else "hosted",
        "session_id": session_id,
        "passed": sum(r["pass"] for r in results),
        "total": len(results),
        "results": results,
    }
    (out_dir / "live_cases.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"\nRESULT: {summary['passed']}/{summary['total']} cases passed -> {out_dir / 'live_cases.json'}"
    )
    return 0 if summary["passed"] == summary["total"] else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--regrade", action="store_true", help="re-score out_dir/live_cases.json only")
    args = ap.parse_args()
    if args.regrade:
        return regrade(args.out_dir / "live_cases.json")
    return asyncio.run(run(args.out_dir, args.base_url.rstrip("/")))


if __name__ == "__main__":
    sys.exit(main())
