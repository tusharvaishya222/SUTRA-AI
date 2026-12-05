"""PCM16 audio synthesis, datacenter noise mixing, speech-band filtering & VAD helpers."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np

NoiseProfile = Literal["fan_hum_65db", "hvac_rack_70db", "loud_dc_75db"]

_PROFILE_SCALE: dict[str, float] = {
    "fan_hum_65db": 0.08,
    "hvac_rack_70db": 0.14,
    "loud_dc_75db": 0.24,
}


def synthesize_pcm16_speech_cadence(
    duration_ms: int = 400,
    sample_rate: int = 24000,
    base_freq: float = 210.0,
) -> bytes:
    """Synthesize deterministic windowed multi-harmonic PCM16 little-endian mono audio."""
    n_samples = max(1, int(sample_rate * (duration_ms / 1000.0)))
    t = np.arange(n_samples, dtype=np.float32) / float(sample_rate)

    # Multi-harmonic speech-like envelope (~4 syllables/sec)
    carrier = (
        0.55 * np.sin(2.0 * math.pi * base_freq * t)
        + 0.28 * np.sin(2.0 * math.pi * (base_freq * 2.0) * t)
        + 0.14 * np.sin(2.0 * math.pi * (base_freq * 3.1) * t)
    )
    envelope = 0.5 * (1.0 - np.cos(2.0 * math.pi * 4.0 * t))
    wave = np.clip(carrier * envelope * 0.45, -1.0, 1.0)
    pcm16 = (wave * 32767.0).astype("<i2")
    return pcm16.tobytes()


def chunk_pcm16(
    pcm_bytes: bytes,
    chunk_ms: int = 40,
    sample_rate: int = 24000,
) -> list[bytes]:
    """Split raw PCM16 mono bytes into fixed-duration frames."""
    bytes_per_chunk = max(2, int(sample_rate * (chunk_ms / 1000.0)) * 2)
    return [
        pcm_bytes[i : i + bytes_per_chunk]
        for i in range(0, len(pcm_bytes), bytes_per_chunk)
        if pcm_bytes[i : i + bytes_per_chunk]
    ]


def generate_server_room_noise(
    duration_ms: int,
    sample_rate: int = 16000,
    profile: NoiseProfile = "hvac_rack_70db",
    seed: int = 42,
) -> np.ndarray:
    """Generate deterministic datacenter noise (60/120 Hz fan hum + HVAC + rack whine)."""
    n_samples = max(1, int(sample_rate * (duration_ms / 1000.0)))
    rng = np.random.default_rng(seed)
    t = np.arange(n_samples, dtype=np.float32) / float(sample_rate)

    scale = _PROFILE_SCALE.get(profile, 0.14)
    fan_hum = 0.5 * np.sin(2.0 * math.pi * 60.0 * t) + 0.3 * np.sin(2.0 * math.pi * 120.0 * t)
    rack_whine = 0.2 * np.sin(2.0 * math.pi * 1850.0 * t)
    airflow = rng.normal(0.0, 0.45, size=n_samples).astype(np.float32)

    raw = (fan_hum + rack_whine + airflow) * scale
    return raw.astype(np.float32)


def mix_pcm16_at_snr(
    signal_pcm: bytes,
    snr_db: float,
    profile: NoiseProfile = "hvac_rack_70db",
    sample_rate: int = 16000,
    seed: int = 42,
) -> bytes:
    """Mix clean PCM16 speech with datacenter noise scaled to exact SNR (dB)."""
    sig = np.frombuffer(signal_pcm, dtype="<i2").astype(np.float32) / 32768.0
    if sig.size == 0:
        return b""

    duration_ms = max(1, round((sig.size / float(sample_rate)) * 1000.0))
    noise = generate_server_room_noise(
        duration_ms=duration_ms,
        sample_rate=sample_rate,
        profile=profile,
        seed=seed,
    )[: sig.size]

    sig_rms = float(np.sqrt(np.mean(sig**2))) or 1e-6
    noise_rms = float(np.sqrt(np.mean(noise**2))) or 1e-6
    desired_noise_rms = sig_rms / (10.0 ** (snr_db / 20.0))
    scaled_noise = noise * (desired_noise_rms / noise_rms)

    mixed = np.clip(sig + scaled_noise, -1.0, 1.0)
    return (mixed * 32767.0).astype("<i2").tobytes()


def compute_rms_dbfs(pcm_bytes: bytes) -> float:
    """Compute RMS amplitude in dBFS for PCM16 mono bytes."""
    samples = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
    if samples.size == 0:
        return -96.0
    rms = float(np.sqrt(np.mean(samples**2)))
    if rms <= 1e-6:
        return -96.0
    return round(20.0 * math.log10(rms), 2)


def apply_speech_band_filter(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """First-order ~250 Hz high-pass filter attenuating steady 60/120 Hz server fan hum."""
    samples = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
    if samples.size < 2:
        return pcm_bytes

    rc = 1.0 / (2.0 * math.pi * 250.0)
    dt = 1.0 / float(sample_rate)
    alpha = rc / (rc + dt)

    filtered = np.empty_like(samples)
    filtered[0] = samples[0]
    prev_y = float(samples[0])
    prev_x = float(samples[0])
    for i in range(1, samples.size):
        cur_x = float(samples[i])
        prev_y = alpha * (prev_y + cur_x - prev_x)
        filtered[i] = prev_y
        prev_x = cur_x

    clipped = np.clip(filtered, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()
