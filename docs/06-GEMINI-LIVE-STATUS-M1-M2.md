# 06 — Gemini Live Prototype: Status, Evidence and What Is Left (M1–M4)

**Submission deadline:** 6 December 2026, 11:59 p.m. IST.
**How to describe the submission:** *Gemini Live on Google Cloud with mocked enterprise actions.*

| Milestone | Scope | Status |
| :--- | :--- | :--- |
| **M1** | Offline hardening: hybrid config, server-issued sessions, bounded Live sessions, playback path, honest metrics | **Done** (5 Dec 2026) |
| **M2** | Live smoke tests + full FinBank rehearsal with a real mic on Gemini Live | **Done** (5 Dec 2026) |
| **M3** | Minimal Cloud Run hosting, reviewer HTTPS/WSS link | **Pending:** needs a separate deployment approval |
| **M4** | Budget/billing verification, handoff report | **Pending** |
| Recording | 1–2 minute demo video | **Pending** |
| Submission | Hackathon form, link, video, description | **Pending** |

---

## 1. Scope decision (supersedes the older phase plans in 02/04/05)

- **In scope:** native audio-to-audio with **Gemini Live (`gemini-3.8-live`) on Vertex AI, `us-central1`**, project `bwgemini-516403`, plus minimal hosting (M3).
- **Out of scope for the submission:** the Gemini Enterprise trial and workspace registration, Vertex AI Agent Engine / Agent Runtime, Cloud SQL, BigQuery, Cloud Storage. `infra/scripts/deploy-agent-engine.py` is kept but **not deployed**.
- **Hybrid mode (`SUTRA_ENV=hybrid`):** Gemini Live is the **only** cloud call. Text answers, drift and embeddings stay local and deterministic (`TEXT_LLM_PROVIDER=local`, the default). `TEXT_LLM_PROVIDER=vertex` is opt-in.
- **Enterprise actions are mocked:** staging portal, mailer, Jira, Slack and tenant CRM run as `mock-services` on `127.0.0.1:8010`.
- **Credentials:** local development uses Application Default Credentials (`gcloud auth application-default login`). No Google keys live in the repo, `.env`, the browser or chat. Hosting (M3) will use a dedicated Cloud Run service account with `roles/aiplatform.user`.

---

## 2. What M1 and M2 delivered

### Voice path
- Browser mic → 16 kHz PCM16 in 40 ms frames → `/ws/voice` → ADK `Runner.run_live` → Gemini Live → 24 kHz PCM16 back. Playback runs in its own 24 kHz `AudioContext`, independent of the mic.
- The page shows a **voice-mode badge** (`· Gemini Live` / text engine), **time to first audio**, a **barge-in** badge, **"Agent audio: X s received · Y s played"** (native-audio evidence), a **level meter**, and two **test-sound** buttons (agent path / plain audio).
- Live failures are labelled on screen (`session.degraded`) and fall back to the deterministic text engine. A failed session is never retried on the same socket.

### Sessions and cost bounds
- `POST /api/session` issues a server-signed session token. Roles come from a server-side persona allowlist, with an optional access code; loopback is allowed when no code is set. The WebSocket authenticates with its **first message**, so no token appears in URLs or logs.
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

## 6. Pending

### M3 — minimal Cloud Run hosting (needs separate deployment approval)
- [ ] One Cloud Run service serving the UI and the voice gateway over HTTPS/WSS (single origin if practical); mock services not exposed publicly.
- [ ] SQLite seeded on start; document what resets on restart (pending actions, staged packs, audit log, session budget).
- [ ] min 0 / max 1 instances, short idle timeout, bounded Live sessions, access code for reviewers.
- [ ] Runtime service account with `roles/aiplatform.user` only; no keys.
- [ ] Prove that health checks, page loads, failed auth and reconnect loops start no inference.
- [ ] Test the real link from a clean browser.

### M4 — budget and handoff
- [ ] Confirm the $50-equivalent budget with 25/50/75% alerts.
- [ ] Once billing posts: Cost table filtered on the named **promotion**, Live SKUs vs hosting/build shown separately. A pending or empty report is not proof.
- [ ] Final handoff: commands, files, tests, native-audio evidence, URL/access, remaining verification.

### Recording (1–2 minutes)
- [ ] Use the rehearsal flow above on the hosted link (or localhost if M3 is not approved), with headphones.
- [ ] Show the on-screen numbers: time to first audio, barge-in ms, "Agent audio played", and the STG-1001-style receipt.

### Submission
- [ ] Hackathon form: link (M3), video, and the description *"Gemini Live on Google Cloud with mocked enterprise actions"*.
- [ ] Deadline: **6 Dec 2026, 11:59 p.m. IST**.
