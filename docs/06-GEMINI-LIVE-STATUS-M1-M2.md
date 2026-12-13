# 06 — Gemini Live Prototype: Status, Evidence and What Is Left (M1–M4)

**Submission deadline:** 6 December 2026, 11:59 p.m. IST.
**How to describe the submission:** *Gemini Live and an ADK agent on Vertex AI Agent Engine, hosted on Google Cloud, with mocked enterprise actions.*

| Milestone | Scope | Status |
| :--- | :--- | :--- |
| **M1** | Offline hardening: hybrid config, server-issued sessions, bounded Live sessions, playback path, honest metrics | **Done** (5 Dec 2026) |
| **M2** | Live smoke tests + full FinBank rehearsal with a real mic on Gemini Live | **Done** (5 Dec 2026) |
| **7-case check** | 5 products × 4 tenants × all outcomes in one Live session | **7/7** on run 3 (6 Dec 2026), see [07 Testing Guide](07-TESTING-GUIDE.md) §C |
| **M3** | Minimal Cloud Run hosting, reviewer HTTPS/WSS link | **Deployed** 6 Dec 2026 as Cloud Run service `sutra-live` (the URL is shared only in the hackathon submission, never in this repo); no access code; checks without a Live session pass; agent audio confirmed audible on the hosted link (revision `sutra-live-00005-t5l`) |
| **M4** | Budget/billing verification | **Done** (6 Dec 2026: budget alerts at 25/50/75%; spend covered by promotional credits) |
| **Agent Engine** | Sutra Decision Agent (ADK) deployed to Vertex AI Agent Engine | **Deployed** (6 Dec 2026: role check passes across 3 identities via `agent-engine-smoke.py`) |
| **Gemini Enterprise** | Enterprise app registration & SSO chat UI | **Status quo (12 Dec 2026): not registered** (no Gemini Enterprise app on the project) |
| Recording | 1–2 minute demo video | **Pending** |
| Submission | Hackathon form, link, video, description | **Pending** |

---

## 1. Scope decision (supersedes the older phase plans in 02/04/05)

- The initial scope covered native audio-to-audio with **Gemini Live (`gemini-3.8-live`) on Vertex AI (`us-central1`)** in the team's GCP project, plus minimal Cloud Run hosting (M3). Agent Engine was outside that scope.
- **6 Dec 2026** — The ADK Decision Agent was deployed to Vertex AI Agent Engine in `us-central1` using `gemini-3.5-flash` via `infra/scripts/deploy-agent-engine.py`. Its seven tools call the Cloud Run backend via `POST /api/agent-tools/*`. Gemini Enterprise remains unregistered.
- **Out of scope for the submission:** the Gemini Enterprise trial and workspace chat registration, Cloud SQL, BigQuery, Cloud Storage.
- The hybrid voice path (`SUTRA_ENV=hybrid`) calls Gemini Live for audio. With the default `TEXT_LLM_PROVIDER=local`, text answers, drift and embeddings stay local and deterministic. `TEXT_LLM_PROVIDER=vertex` is opt-in. Agent Engine runs as a separate cloud service.
- **Enterprise actions are mocked:** staging portal, mailer, Jira, Slack and tenant CRM run as `mock-services` on `127.0.0.1:8010`.
- **Credentials:** local development uses Application Default Credentials (`gcloud auth application-default login`). No Google keys live in the repo, `.env`, the browser or chat. Hosting (M3) uses a dedicated Cloud Run service account with `roles/aiplatform.user`.

---

## 2. What M1 and M2 delivered

### Voice path
- Browser mic → 16 kHz PCM16 in 40 ms frames → `/ws/voice` → ADK `Runner.run_live` → Gemini Live → 24 kHz PCM16 back. Playback runs in its own 24 kHz `AudioContext`, independent of the mic.
- The page shows a **voice-mode badge** (`Voice: Gemini Live` / text engine), **time to first audio** ("Answered in X s") and a **barge-in** badge ("Stopped in X ms"). The audio checks (**"Agent audio: X s received · Y s played"**, the **level meter** and the two **test-tone** buttons) are in the **Diagnostics** drawer, shown only at `/voice?debug=1`.
- Live failures are labelled on screen (`session.degraded`) and fall back to the deterministic text engine. A failed session is never retried on the same socket.

### Sessions and cost bounds
- `POST /api/session` issues a server-signed session token. Roles come from a server-side persona allowlist; there is no access code, and requests are rate-limited per IP. The WebSocket authenticates with its **first message**, so no token appears in URLs or logs.
- **Gemini Live opens only on a real user turn:** typed text, or voiced mic audio above −40 dBFS. Page loads, `session.start`, silence, health checks, reconnects and bad tokens never open a session (tested).
- Caps: `MAX_LIVE_SESSIONS` per process, `max_live_sessions_per_user`, and `MAX_VOICE_SESSION_SEC` (watchdog). Closing a session is time-bounded, even when ADK's `run_live` ignores the first cancel.

### Conversation behaviour
- **Grounding:** tool arguments are normalised against the capability catalog ("Postgres sixteen", "password rotation" → `PostgreSQL 16` / `rotate_password`). Exact arguments are tried first, so newly learned capabilities stay exact. `tenant_pack_check` also accepts product names.
- **Answer once:** when Gemini starts another spoken turn after a finished answer (triggered by late tool results), that turn is muted until the user speaks, types or clicks.
- **Barge-in:** when the caller speaks over agent audio for 3 voiced frames (≈120 ms), the server flushes playback and drops the rest of the old turn, then reports the measured delay. This also covers audio Gemini has already finished generating but the browser is still playing. The **Ruko** button mutes the agent and voids a pending proposal.
- **Confirmation gate:** `propose_action` → the user's own words → `execute_confirmed_action`. "nahi / mat karo / ruko / rehne do" cancel; conditional words ("par", "pehle", "check", "agar") never confirm. After a cancel the agent must create a **new** proposal; an old `action_id` is refused (`ACTION_CANCELLED`).

### Fixes found by running it for real
| Problem | Fix |
| :--- | :--- |
| ADK needed Vertex settings as process env | `export_vertex_env()` sets `GOOGLE_GENAI_USE_VERTEXAI/PROJECT/LOCATION` |
| Paraphrased tool arguments made a supported combination look "not verified" | Catalog normalisation with an exact-first lookup |
| Answer spoken twice | Answer-once mute plus an instruction rule |
| Server could hang closing a Live session | Bounded close with repeated cancel; the watchdog stays as a backstop |
| Ruko button did not stop Gemini in Live mode | `user_stop()` mutes the agent and voids the pending proposal |
| Interrupting buffered audio did nothing | Server-side local barge-in, measured |
| Staging failed: `localhost` → IPv6 timeout on Windows | Mock services URL is now `http://127.0.0.1:8010` everywhere |
| Latency clock restarted by a cough during an answer (8–29 ms "TTFA") | Clock restarts only for a real turn or a barge-in |

---

## 3. Evidence (measured, 5 Dec 2026)

Raw files are in [`docs/evidence/m2/`](evidence/m2/). Audio WAVs stay local under `benchmarks/output/` (git-ignored).

| Run | What it proves | Numbers |
| :--- | :--- | :--- |
| Smoke 1 (scripted speech) | Mic PCM reaches Gemini and native audio comes back | 9.4 s up, 13.7 s of Gemini audio, first audio 2.3 s after speech ended; answer **wrong** (before fixes) |
| Smoke 2 | Grounded answer with citations | 24.6 s audio (spoken twice, which led to the answer-once fix), first audio 2.6 s |
| Smoke 3 (browser, typed) | Returned audio **actually plays** in the page | 11.6 s received, **11.6 s played** (278,882 samples at 24 kHz) |
| Smoke 4 | Answer once | 13.8 s audio, single answer, first audio 2.4 s, `action.proposal` emitted, nothing executed |
| **Rehearsal (real mic, wired headphones)** | Full FinBank flow | see below |

**Rehearsal session `web-q9cxb6hb` (audit log):**
1. A Hinglish question got a grounded answer: FinBank is on pg-connector v3.8, and v3.9 is required (PAM-4821 / PAM-4890).
2. Spoken interruptions flushed playback **80, 79 and 80 ms** after speech onset. This is server-measured, and most of it is the deliberate 3-frame debounce.
3. Proposal `act-89b85532eda2`, then *"Haan, kar do."* → `CONFIRM` → executed → **STG-1001 staged** (pg-connector v3.9).
4. The same action proposed again (`act-d22f470e1458`), then *"Nahi."* → `CANCEL` → **not executed**.
5. Mock state afterwards: exactly **1** pack staged, 0 briefs, 0 tickets. 0 errors.
6. Time to first audio over 8 real turns: **median 1.7 s**, range 1.3–4.8 s. The 4.8 s turn ran three tool calls in a row. Four artifact values (8–29 ms) are listed separately, not hidden.

An earlier attempt is also on record: *"Kar do"* on a proposal that "Ruko"/"Nahi" had already cancelled was **refused** by the gate (`ACTION_CANCELLED`).

Live usage so far: **8 short sessions** (4 smoke, 4 rehearsal page loads), each capped at 90–300 s.

---

## 4. How to run it

```powershell
# Offline (no cloud): tests, lint and the walkthrough
cd backend; .\.venv\Scripts\python.exe -m pytest -c pyproject.toml --rootdir . ..\tests -q
cd ..\frontend; pnpm exec tsc --noEmit; pnpm lint; pnpm test; pnpm build

# Live rehearsal on localhost (real Gemini Live, bounded: 3 sessions x 300 s by default)
powershell -ExecutionPolicy Bypass -File scripts\start-rehearsal.ps1
#   open http://127.0.0.1:3000/voice in Chrome, headphones on; Ctrl+C stops everything

# One scripted Live smoke test (needs the backend running in hybrid mode)
backend\.venv\Scripts\python.exe scripts\live-smoke.py <question_16k.wav> <out_dir>
```

Rehearsal lines: "FinBank pe Postgres sixteen, scram-sha-256 password rotation chalega kya?" → interrupt with "Ruko. Sirf version batao" → "Nahi." on a card → "Theek hai, … stage karne ka proposal do" → "Haan, stage kar do."

---

## 5. Known limitations

- Gemini still sometimes calls `tenant_pack_check` twice, which adds latency on the first question.
- If a proposal is created in a muted follow-up turn, its read-back is not spoken. The card still shows, and the gate is unaffected.
- Speakers instead of headphones let the agent hear itself, which causes false barge-ins and disables the answer-once mute.
- The FB-01 / FB-02 benchmark targets in the README are **not** yet met with live numbers. The quoted figures are the measured ones above.

---

## 6. Hosting, billing and submission checklist

### M3 — minimal Cloud Run hosting (deployed)
- [x] One image (`infra/Dockerfile.live`): static UI export + API + `/ws/voice` on one origin; mock services on `127.0.0.1:8010` inside the container only.
- [x] SQLite seeded at build time, copied fresh on every start. What resets is listed in [07 §E](07-TESTING-GUIDE.md#what-resets-on-restart-cloud-run-scales-to-zero-when-idle).
- [x] `deploy-live.ps1`: min 0 / max 1, concurrency 10, 900 s timeout, `LIVE_IDLE_SEC=120`, `MAX_VOICE_SESSION_SEC=300`, `MAX_LIVE_SESSIONS=20` per instance start, 5 per reviewer.
- [x] Hosted mode refuses to start without a ≥32-char signing secret; `/api/session` is rate-limited per IP. The reviewer access code used at first was removed on 6 Dec 2026 so judges can open the link directly; cost stays bounded by the Live session caps and the time/idle limits.
- [x] Runtime service account `sutra-live-runtime` with `roles/aiplatform.user` only; no keys created.
- [x] Offline proof that page loads, health checks and failed auth open no Live session (`tests/integration/test_m3_hosting.py`), plus a local hosted-mode smoke (07 §B).
- [x] **Deployed** as service `sutra-live` in `us-central1` (URL kept out of the repo). A separate build account `sutra-live-build` (source read, push to the `sutra` repo, log writer) was needed: newer projects build as the default compute account, which could not read its own upload.
- [x] Hosted checks (6 Dec 2026, on the first, code-gated revision), none of which opened a Live session:
  - `/api/health` 200 (`/healthz` is reserved by Cloud Run's front end, hence the alias);
  - `/`, `/voice/`, `/console/` and `/briefs/?id=…` all 200;
  - `/api/session`: no code 401, wrong code 401, right code 200, disallowed persona 403 (the code is now removed: any allowlisted persona gets 200);
  - a WSS connection with a bogus token is closed with 4401;
  - mocks not reachable (`/inspection/state` 404);
  - in a clean browser the page is a secure context, and every request goes to the single origin;
  - Cloud Logging: **0** `live session` lines across 22 requests (including 401/403 and the rejected WebSocket);
  - service settings: max 1 instance (min 0), concurrency 10, timeout 900 s, runtime account `sutra-live-runtime`.
- [x] Voice on the hosted link: agent audio audible in Chrome on Windows (confirmed by the user, 6 Dec 2026, revision `sutra-live-00005-t5l`). The idle close (07 §E row 7) and the optional 7 cases against the link (row 8) were not run there.
- [x] Playback fix: the agent-path test tone and replies were silent on a 48 kHz Realtek headphone output while the plain `<audio>` test played. The worklet rendered every sample, but the playback context was forced to 24 kHz. The context now runs at the device's native rate and the worklet resamples 24 kHz → native with linear interpolation (checked in Chrome: 24,000 samples in ≈ 0.98 s at 48 kHz, tone stays at 440 Hz).
- Deploy fixes found on the way: pnpm pinned (instead of corepack); `numpy` moved from dev to runtime dependencies (the first revision crashed on import).
- Note: Live budget counters are in memory, so they reset when the instance restarts. With no access code, keeping the URL private (submission only) and the caps above are the only limits.

### M4 — budget and billing
- [x] Budget confirmed (6 Dec 2026, Console → Billing → Budgets & alerts): ₹4,652 (≈ $50) per month for the team's GCP project, with alerts at **25%, 50% and 75%** of actual spend emailed to billing admins and users. Promotional credits are **not** subtracted, so the alerts track real usage even while the hackathon credit pays for it. No spend cap.
- [x] Costs posted for 1–6 Dec 2026 (the team's GCP project, by SKU), every line fully offset by the promotion (subtotal ₹0.00):

  | Service | SKU | Usage | Cost |
  | :--- | :--- | ---: | ---: |
  | Vertex AI | Gemini 3.8 Live Text Input | 605,656 | ₹41.99 |
  | Vertex AI | Gemini 3.8 Live Audio Input | 115,439 | ₹32.01 |
  | Vertex AI | Gemini 3.8 Live Audio Output | 11,311 | ₹12.55 |
  | Vertex AI | Gemini 3.8 Live Text Output | 4,591 | ₹1.91 |
  | Cloud Run | CPU, memory, requests, egress | 77 s CPU, 39 requests | ₹0.19 |
  | Cloud Build | e2-standard-2 build time | 10.7 min | ₹0.00 |
  | Artifact Registry | egress | 0 GiB | ₹0.00 |
  | **Total** | | | **₹88.65** (₹88.47 after ₹0.18 savings) |

  Gemini Live is ≈ 99.8% of the cost; hosting and builds are under ₹0.20. Credit "Marketing - Build with Gemini SU Hackathon India": ₹9,434.53 of ₹9,523 left (₹88.47 used, matching the budget), expires 31 Dec 2026.
### Handoff
- [ ] Final handoff: commands, files, tests, native-audio evidence, URL/access, remaining verification.

### Recording (1–2 minutes)
- [ ] Follow the scene-by-scene script in [08-DEMO-VIDEO-SCRIPT.md](08-DEMO-VIDEO-SCRIPT.md), recorded locally with `scripts/start-rehearsal.ps1` and headphones (it builds on the rehearsal flow above).
- [ ] Show the on-screen numbers: time to first audio, barge-in ms, "Agent audio played", and the STG-1001-style receipt.

### Submission
- [ ] Submit the M3 link, video and the description at the top of this document in the hackathon form.
- [ ] Deadline: **6 Dec 2026, 11:59 p.m. IST**.
