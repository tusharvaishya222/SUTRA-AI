"""Live benchmarks: the numbers FB-01 / FB-02 cannot produce offline.

Both tests are skipped unless SUTRA_LIVE_BENCH=1, SUTRA_ENV is hybrid|gcp with Vertex
credentials, and the labelled fixtures exist. They spend real Gemini credits.

  FB-01 live: fixtures/audio/live/manifest.json + 16 kHz mono PCM16 WAVs recorded by people
              (Hinglish / Hindi, ideally in a noisy room). Streams each WAV in real time through
              /ws/voice -> Gemini Live, and reports real time-to-first-audio plus entity accuracy
              on Gemini's own transcript of the audio.
  FB-02 live: fixtures/drift/openbao_labeled_prs.jsonl, real openbao PRs labelled by a person
              (see fixtures/drift/README.md). Reports precision/recall of the configured LLM.

Run (backend dir):  $env:SUTRA_LIVE_BENCH=1; uv run pytest -m live -s
"""

from __future__ import annotations

import importlib.util
import json
import os
import statistics
import sys
import time
import wave
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from app.core.audio import mix_pcm16_at_snr
from app.core.auth import UserContext, issue_session_token
from app.core.config import Settings
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
LIVE_AUDIO = REPO_ROOT / "fixtures" / "audio" / "live"
LABELLED_PRS = REPO_ROOT / "fixtures" / "drift" / "openbao_labeled_prs.jsonl"
REPORT_DIR = REPO_ROOT / "benchmarks" / "output"
FIELDS = ("product", "connector", "capability_key", "auth_mode", "tenant_id")
CHUNK_MS = 100


def _require_live() -> Settings:
    if os.environ.get("SUTRA_LIVE_BENCH") != "1":
        pytest.skip("set SUTRA_LIVE_BENCH=1 to spend real Gemini credits")
    settings = Settings()
    if settings.sutra_env not in ("hybrid", "gcp") or not settings.google_cloud_project:
        pytest.skip("needs SUTRA_ENV=hybrid|gcp and GOOGLE_CLOUD_PROJECT")
    if settings.gemini_live_model.startswith("mock"):
        pytest.skip("GEMINI_LIVE_MODEL is still a mock id")
    return settings


def _load_mock_app():
    mock_dir = REPO_ROOT / "mock-services"
    name = "sutra_mock_services_live_bench"
    spec = importlib.util.spec_from_file_location(
        name, mock_dir / "app" / "__init__.py", submodule_search_locations=[str(mock_dir / "app")]
    )
    assert spec and spec.loader
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[name] = pkg
    spec.loader.exec_module(pkg)
    main_spec = importlib.util.spec_from_file_location(f"{name}.main", mock_dir / "app" / "main.py")
    assert main_spec and main_spec.loader
    mod = importlib.util.module_from_spec(main_spec)
    sys.modules[f"{name}.main"] = mod
    main_spec.loader.exec_module(mod)
    return mod.create_app(REPO_ROOT / "fixtures" / "synthetic-enterprise")


def _read_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise AssertionError(f"{path.name}: need 16 kHz mono 16-bit PCM")
        return w.readframes(w.getnframes())


@pytest.mark.live
@pytest.mark.benchmark
async def test_fb01_live_audio(tmp_path: Path) -> None:
    settings = _require_live()
    manifest_path = LIVE_AUDIO / "manifest.json"
    if not manifest_path.exists():
        pytest.skip("no recordings: add fixtures/audio/live/manifest.json (see README there)")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    snrs = manifest.get("snr_db", [None, 10.0, 5.0])  # None = as recorded

    db = tmp_path / "live.db"
    await seed_database(
        db_path=db,
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
        fixtures_dir=REPO_ROOT / "fixtures" / "synthetic-enterprise",
    )
    rows = []
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_load_mock_app()), base_url="http://mock"
    ) as mock_client:
        container = build_container(
            settings=settings.model_copy(update={"database_url": str(db)}),
            db_path=db,
            artifact_dir=tmp_path / "artifacts",
            repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
            http_client=mock_client,
        )
        app = create_app(container=container)
        token = issue_session_token(
            UserContext(user_id="bench-live", role="support_engineer"), settings.sutra_jwt_secret
        )
        silence = b"\x00\x00" * (16000 * CHUNK_MS // 1000)
        with TestClient(app) as client:
            for i, item in enumerate(manifest["utterances"]):
                for snr in snrs:
                    pcm = _read_wav(LIVE_AUDIO / item["wav"])
                    if snr is not None:
                        pcm = mix_pcm16_at_snr(
                            pcm, snr_db=snr, profile="hvac_rack_70db", sample_rate=16000, seed=i
                        )
                    with client.websocket_connect(f"/ws/voice/live-{i}-{snr}?token={token}") as ws:
                        ws.receive_json()
                        ws.send_json(
                            {
                                "type": "session.start",
                                "tenant_id": item.get("tenant_id") or "finbank",
                            }
                        )
                        step = 16000 * 2 * CHUNK_MS // 1000
                        for off in range(0, len(pcm), step):  # real-time pacing
                            ws.send_bytes(pcm[off : off + step])
                            time.sleep(CHUNK_MS / 1000)  # noqa: ASYNC251 - sync TestClient, real-time pacing
                        for _ in range(15):  # 1.5 s trailing silence for end-of-speech detection
                            ws.send_bytes(silence)
                            time.sleep(CHUNK_MS / 1000)  # noqa: ASYNC251 - sync TestClient, real-time pacing
                        heard, ttfa, mode = "", None, None
                        for _ in range(400):
                            msg = ws.receive()
                            if not msg.get("text"):
                                continue
                            ev = json.loads(msg["text"])
                            if ev["type"] == "session.degraded":
                                pytest.fail(f"live session degraded: {ev['reason']}")
                            if ev["type"] == "transcript.final" and ev["speaker"] == "user":
                                heard += " " + ev["text"]
                            if ev["type"] == "metrics.turn":
                                ttfa, mode = ev["ttfa_ms"], ev.get("mode")
                                break
                    got = await container.llm.extract_entities(heard)  # the product's own extractor
                    rows.append(
                        {
                            "wav": item["wav"],
                            "snr_db": snr,
                            "heard": heard.strip(),
                            "ttfa_ms": ttfa,
                            "mode": mode,
                        "style": item.get("style"),
                            "fields_correct": sum(got.get(f) == item.get(f) for f in FIELDS),
                        }
                    )

    assert all(r["mode"] == "gemini_live" for r in rows), "turns did not run on Gemini Live"
    ttfas = sorted(r["ttfa_ms"] for r in rows if r["ttfa_ms"])
    report = {
        "mode": "gemini_live_audio",
        "model": settings.gemini_live_model,
        "recordings": len(manifest["utterances"]),
        "turns": len(rows),
        "p50_ttfa_ms": statistics.median(ttfas) if ttfas else None,
        "p95_ttfa_ms": ttfas[max(0, int(0.95 * len(ttfas)) - 1)] if ttfas else None,
        "entity_accuracy_on_heard_transcript": round(
            sum(r["fields_correct"] for r in rows) / (len(rows) * len(FIELDS)), 4
        ),
        "by_snr": {
            str(s): round(
                statistics.mean(
                    r["fields_correct"] / len(FIELDS) for r in rows if r["snr_db"] == s
                ),
                4,
            )
            for s in snrs
        },
        "by_style": {
            st: round(statistics.mean(r["fields_correct"] / len(FIELDS) for r in rows if r["style"] == st), 4)
            for st in sorted({r["style"] for r in rows if r["style"]})
        },
        "rows": rows,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "fb01_live_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))


@pytest.mark.live
@pytest.mark.benchmark
async def test_fb02_real_openbao_prs(tmp_path: Path) -> None:
    settings = _require_live()
    if not LABELLED_PRS.exists():
        pytest.skip(
            "no labelled PRs: add fixtures/drift/openbao_labeled_prs.jsonl (see README there)"
        )
    cases = [
        json.loads(line)
        for line in LABELLED_PRS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    container = build_container(
        settings=settings.model_copy(
            update={
                "database_url": str(tmp_path / "fb02live.db"),
                "max_daily_drift_llm_calls": len(cases) + 5,
            }
        ),
        db_path=tmp_path / "fb02live.db",
        artifact_dir=tmp_path / "artifacts",
        repo_dir=REPO_ROOT / ".cache" / "openbao-repo",
    )
    await container.store.initialize()
    tp = fp = tn = fn = 0
    costs, misses = [], []
    for c in cases:
        res = await container.knowledge_builder.analyze_pr_event(
            pr_number=c["pr_number"],
            commit_sha=c["commit_sha"],
            connector=c["connector"],
            code_path=c["code_path"],
            doc_path=c["doc_path"],
            diff_text=c["diff_text"],
            doc_excerpt=c["doc_excerpt"],
        )
        costs.append(float(res["estimated_cost_inr"]))
        pred, exp = bool(res["drift_detected"]), bool(c["expected_drift"])
        tp += pred and exp
        fp += pred and not exp
        tn += (not pred) and (not exp)
        fn += (not pred) and exp
        if pred != exp:
            misses.append({"pr_number": c["pr_number"], "expected": exp, "predicted": pred})
    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    report = {
        "mode": "llm_on_human_labelled_real_openbao_prs",
        "model": settings.gemini_code_model,
        "prs": len(cases),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(2 * precision * recall / max(precision + recall, 1e-9), 4),
        "avg_cost_inr": round(sum(costs) / len(costs), 2),
        "misses": misses,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "fb02_live_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
