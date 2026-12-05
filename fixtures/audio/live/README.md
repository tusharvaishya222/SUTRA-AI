# Live FB-01 recordings

Real speech for `tests/benchmarks/test_live_harness.py::test_fb01_live_audio`.
Record 15–25 short questions from 2–3 different speakers. Use Hinglish and Devanagari Hindi, plus a few in a genuinely noisy room. Save each one as a **16 kHz mono 16-bit WAV**.

`manifest.json`:

```json
{
  "snr_db": [null, 10.0, 5.0],
  "utterances": [
    {"wav": "u01.wav", "said": "FinBank pe PG 16 scram-sha-256 rotation chalega?",
     "product": "PostgreSQL 16", "connector": "pg-connector",
     "capability_key": "rotate_password", "auth_mode": "scram-sha-256", "tenant_id": "finbank"}
  ]
}
```

`null` in `snr_db` replays the recording as is; the other values add synthetic rack noise at that SNR.
The expected fields use the same vocabulary as `fixtures/audio/hinglish_bench.json`.
Do not commit recordings of people who have not agreed to it.
