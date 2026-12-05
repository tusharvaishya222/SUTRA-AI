# Recording script: 15 clips for the live FB-01 benchmark

**What this tests:** whether Gemini Live hears a real Indian support engineer correctly (product, version, auth mode, tenant), in noise, and how fast it starts answering.

**How to record**
- Use a phone voice-memo app or a laptop mic. Hold it as you would on a call.
- Speak naturally, the way you'd ask a colleague. Don't read robotically, and pauses or "umm" are fine.
- Leave about 0.5 s of silence before and after each sentence. Take one clip per file.
- u01–u13: record in a normal room. u14–u15: record next to a running AC, fan, desktop tower or kitchen chimney. That's real noise; synthetic noise is also added automatically at 10 dB and 5 dB.
- If you can, have 1–2 other people record a few clips (different voices and accents make the number more credible).
- Ask for consent before using anyone else's voice. The WAVs are git-ignored, so voices never get committed.

**Convert to the format the harness needs** (16 kHz, mono, 16-bit WAV). With ffmpeg installed:

```powershell
ffmpeg -i u01.m4a -ar 16000 -ac 1 -sample_fmt s16 u01.wav
```

Put the `.wav` files in `fixtures/audio/live/`.

| File | Style | Say this |
|---|---|---|
| u01 | Hinglish | FinBank pe PG sixteen scram-sha-256 password rotation chalega kya? |
| u02 | Hinglish | Bhai FinBank ka Postgres out-of-sync reconcile supported hai ya nahi? |
| u03 | Hinglish | AcmeBank pe MySQL eight caching sha2 password rotation batao. |
| u04 | Hinglish | MetroTel pe Linux SSH ed25519 CA key rotate chalega? |
| u05 | Hinglish | IndusPay ke Valkey seven pe TLS ACL password rotation supported hai? |
| u06 | Hinglish | Oracle nineteen C PDB reconcile FinBank pe chalega? |
| u07 | Hinglish | AcmeBank pe InfluxDB two bearer token rotation chalega? |
| u08 | Hinglish + fillers | Haan toh, umm, MetroTel ke Cassandra four mein TLS password rotation ka status kya hai? |
| u09 | Hindi | क्या फिनबैंक पर पोस्टग्रेस सोलह में स्क्रैम पासवर्ड रोटेशन चलेगा? |
| u10 | Hindi | एक्मीबैंक पर माई एस क्यू एल आठ का पासवर्ड रोटेशन सपोर्टेड है क्या? |
| u11 | Hindi | मेट्रोटेल पर लिनक्स एस एस एच की चाबी बदलनी है, चलेगा? |
| u12 | Hindi | इंडसपे पर पोस्टग्रेस का आउट ऑफ सिंक रिकंसाइल होगा क्या? |
| u13 | English (Indian accent) | Is PostgreSQL sixteen scram-sha-256 rotation supported on AcmeBank? |
| u14 | Hinglish, **real noise** | FinBank PG sixteen md5 TLS rotation chalega kya? Jaldi batao. |
| u15 | Hinglish, **real noise** | IndusPay pe PG sixteen scram rotation fail hoga kya? |

For the Hindi rows (u09–u12), say them as you naturally would in Hindi. Product names like Postgres and MySQL will come out in English sounds anyway; that's the point of the test.

**Run it** (hybrid credentials needed, costs a few rupees per clip):

```powershell
cd D:\Sutra\SUTRA-AI\backend; $env:SUTRA_LIVE_BENCH='1'; uv run pytest -m live -s -k fb01
```

The report goes to `benchmarks/output/fb01_live_report.json`: p50/p95 time-to-first-audio, entity accuracy overall, by noise level and by style.
