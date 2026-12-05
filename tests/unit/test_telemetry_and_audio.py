"""Unit tests for audio PCM/noise utilities and telemetry unit economics."""

from __future__ import annotations

import math

import numpy as np

from app.core.audio import (
    apply_speech_band_filter,
    chunk_pcm16,
    compute_rms_dbfs,
    generate_server_room_noise,
    mix_pcm16_at_snr,
    synthesize_pcm16_speech_cadence,
)
from app.core.telemetry import estimate_turn_cost_inr, summarize_hud_metrics


def test_audio_synthesis_chunking_and_snr_mixing() -> None:
    clean_24k = synthesize_pcm16_speech_cadence(duration_ms=400, sample_rate=24000)
    chunks = chunk_pcm16(clean_24k, chunk_ms=40, sample_rate=24000)
    assert len(chunks) == 10
    assert len(chunks[0]) == 1920  # 40ms @ 24kHz * 2 bytes

    clean_16k = synthesize_pcm16_speech_cadence(duration_ms=500, sample_rate=16000)
    assert compute_rms_dbfs(clean_16k) > -30.0
    assert compute_rms_dbfs(b"") == -96.0

    for profile in ("fan_hum_65db", "hvac_rack_70db", "loud_dc_75db"):
        noise = generate_server_room_noise(500, sample_rate=16000, profile=profile)  # type: ignore[arg-type]
        assert noise.shape == (8000,)
        mixed = mix_pcm16_at_snr(clean_16k, snr_db=10.0, profile=profile, sample_rate=16000)  # type: ignore[arg-type]
        assert len(mixed) == len(clean_16k)

    # Verify speech-band high-pass attenuates pure 60 Hz server fan hum
    t = np.arange(16000, dtype=np.float32) / 16000.0
    hum_60hz = (0.5 * np.sin(2.0 * math.pi * 60.0 * t) * 32767.0).astype("<i2").tobytes()
    filtered_hum = apply_speech_band_filter(hum_60hz, sample_rate=16000)
    assert compute_rms_dbfs(filtered_hum) < compute_rms_dbfs(hum_60hz) - 6.0


def test_telemetry_cost_and_hud_summary() -> None:
    cost = estimate_turn_cost_inr(audio_seconds=60.0, tool_calls=2, provider_mode="mock")
    assert 4.0 <= cost <= 5.0

    empty_hud = summarize_hud_metrics([], open_drift_alerts=1, pending_reviews=2)
    assert empty_hud["total_queries"] == 0
    # No data must not render as a target figure.
    assert empty_hud["p50_ttfa_ms"] is None and empty_hud["resolved_onsite_pct"] is None
    assert empty_hud["estimated_roi_multiplier"] is None

    events = [
        {"ttfa_ms": 620, "barge_in_cancel_ms": 80, "estimated_cost_inr": 4.5, "resolved_onsite": 1},
        {"ttfa_ms": 740, "barge_in_cancel_ms": 110, "estimated_cost_inr": 4.9, "resolved_onsite": 1},
    ]
    hud = summarize_hud_metrics(events, open_drift_alerts=3, pending_reviews=1)
    assert hud["total_queries"] == 2
    assert hud["p50_ttfa_ms"] == 680
    assert hud["resolved_onsite_pct"] == 100.0
    assert hud["open_drift_alerts"] == 3
