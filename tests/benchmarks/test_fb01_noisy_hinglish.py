"""FB-01 (mock, Stage A): gateway overhead + text-entity accuracy. NOT a voice benchmark.

What this measures (offline, SUTRA_ENV=mock):
- WebSocket gateway overhead from a typed transcript to the first synthetic audio chunk.
- Deterministic entity extraction on the *clean* reference transcripts.
- The confirmation classifier on noisy-transcript strings.
What it does not measure: speech recognition, noise robustness (the noisy PCM sent below is
ignored by the mock engine), model latency or real TTFA. Those come from
tests/benchmarks/test_live_harness.py::test_fb01_live_audio (hybrid, real recordings).
"""

from __future__ import annotations

import importlib.util
import json
import statistics
import sys
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from app.core.audio import mix_pcm16_at_snr, synthesize_pcm16_speech_cadence
from app.core.config import Settings
from app.core.confirmation import classify_confirmation_utterance
from app.core.container import build_container
from app.main import create_app
from app.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_FIXTURE = REPO_ROOT / "fixtures" / "audio" / "hinglish_bench.json"
MOCK_SERVICES_DIR = REPO_ROOT / "mock-services"


def _load_mock_app():
    pkg_name = "sutra_mock_services_fb01"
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


def _drain_turn(ws) -> tuple[list[dict], int]:
    events: list[dict] = []
    audio_chunks = 0
    while True:
        msg = ws.receive()
        if msg.get("bytes") is not None:
            audio_chunks += 1
            if audio_chunks >= 1 and any(e.get("type") == "metrics.turn" for e in events):
                break
        elif msg.get("text") is not None:
            parsed = json.loads(msg["text"])
            events.append(parsed)
            if parsed.get("type") == "metrics.turn" and audio_chunks >= 1:
                break
    return events, audio_chunks


@pytest.mark.benchmark
async def test_fb01_noisy_hinglish_latency_barge_in_and_entity_f1(tmp_path: Path) -> None:
    bench = json.loads(BENCH_FIXTURE.read_text(encoding="utf-8"))
    db_file = tmp_path / "fb01.db"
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

        ttfa_samples: list[int] = []
        barge_in_samples: list[int] = []
        correct_fields = 0
        total_fields = 0
        snr_profiles = [
            ("fan_hum_65db", 15.0),
            ("hvac_rack_70db", 10.0),
            ("loud_dc_75db", 5.0),
        ]
        clean_probe = synthesize_pcm16_speech_cadence(duration_ms=120, sample_rate=16000)

        # 1. Run 25 Hinglish utterances across 15 / 10 / 5 dB SNR datacenter noise
        with TestClient(app) as client:
            with client.websocket_connect("/ws/voice/fb01-utterances?role=support_engineer") as ws:
                assert ws.receive_json()["type"] == "session.ready"
                ws.send_json({"type": "session.start", "stream_chunk_delay_ms": 0})
                assert ws.receive_json()["type"] == "session.ready"

                for idx, item in enumerate(bench["utterances"]):
                    profile, snr_db = snr_profiles[idx % len(snr_profiles)]
                    noisy_pcm = mix_pcm16_at_snr(
                        clean_probe, snr_db=snr_db, profile=profile, sample_rate=16000, seed=idx
                    )
                    ws.send_bytes(noisy_pcm)
                    ws.send_json({"type": "text.utterance", "text": item["text"]})
                    events, _ = _drain_turn(ws)
                    metrics = next(e for e in events if e.get("type") == "metrics.turn")
                    ttfa_samples.append(int(metrics["ttfa_ms"]))

                    extracted = await container.llm.extract_entities(item["text"])
                    for field in ("product", "connector", "capability_key", "auth_mode", "tenant_id"):
                        total_fields += 1
                        if extracted.get(field) == item[field]:
                            correct_fields += 1

            # 2. Run 10 mid-sentence barge-in pairs
            with client.websocket_connect("/ws/voice/fb01-barge?role=support_engineer") as ws_b:
                assert ws_b.receive_json()["type"] == "session.ready"
                ws_b.send_json(
                    {
                        "type": "session.start",
                        "tenant_id": "finbank",
                        "stream_chunk_delay_ms": 20,
                    }
                )
                assert ws_b.receive_json()["type"] == "session.ready"

                for pair in bench["barge_in_pairs"]:
                    ws_b.send_json({"type": "text.utterance", "text": pair["initial"]})
                    _drain_turn(ws_b)
                    ws_b.send_json({"type": "audio.vad_speech_start"})
                    for _ in range(30):
                        msg = ws_b.receive()
                        if msg.get("text"):
                            data = json.loads(msg["text"])
                            if data.get("type") == "agent.barge_in":
                                barge_in_samples.append(int(data["barge_in_cancel_ms"]))
                                break
                    extracted_int = await container.llm.extract_entities(pair["interrupt"])
                    assert extracted_int["auth_mode"] == pair["expected_auth"]

    # 3. Evaluate 5 noisy confirmations
    conf_correct = sum(
        1
        for c in bench["confirmations"]
        if classify_confirmation_utterance(c["text"], confidence=c["confidence"])
        == c["expected_intent"]
    )
    confirmation_accuracy = conf_correct / len(bench["confirmations"])

    sorted_ttfa = sorted(ttfa_samples)
    p50_ttfa = statistics.median(sorted_ttfa)
    p95_ttfa = sorted_ttfa[max(0, int(0.95 * len(sorted_ttfa)) - 1)]
    sorted_barge = sorted(barge_in_samples)
    p95_barge = sorted_barge[max(0, int(0.95 * len(sorted_barge)) - 1)]
    entity_f1 = correct_fields / total_fields

    # Stage A Gateway Overhead + Accuracy SLA Gates
    assert p50_ttfa <= 150.0, f"p50 TTFA gateway overhead exceeded 150ms: {p50_ttfa}"
    assert p95_ttfa <= 150.0, f"p95 TTFA gateway overhead exceeded 150ms: {p95_ttfa}"
    assert p95_barge <= 150.0, f"p95 barge-in cancel exceeded 150ms: {p95_barge}"
    assert entity_f1 >= 0.92, f"Entity F1 below 0.92: {entity_f1:.3f}"
    assert confirmation_accuracy == 1.0

    report_dir = REPO_ROOT / "benchmarks" / "output"
    report_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "mode": "mock_text_engine_gateway",
        "measures": [
            "gateway overhead: typed transcript -> first synthetic audio chunk",
            "deterministic entity extraction on clean reference transcripts",
            "confirmation classifier on transcript strings",
        ],
        "does_not_measure": [
            "speech recognition or noise robustness (noisy PCM is sent but ignored by the mock)",
            "Gemini Live model latency / real time-to-first-audio",
        ],
        "utterances_tested": len(bench["utterances"]),
        "barge_in_pairs_tested": len(barge_in_samples),
        "noise_injected_but_ignored_db": [15.0, 10.0, 5.0],
        "p50_gateway_overhead_ms": p50_ttfa,
        "p95_gateway_overhead_ms": p95_ttfa,
        "p95_barge_in_cancel_ms": p95_barge,
        "entity_accuracy_on_clean_text": round(entity_f1, 4),
        "confirmation_accuracy": confirmation_accuracy,
    }
    (report_dir / "fb01_latency_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
