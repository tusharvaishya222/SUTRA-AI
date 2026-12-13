# 07 — Testing Guide (offline, local Gemini Live, 8-case check, hosted link)

This guide covers every test, what it costs, and how to read the result. The levels go from free to paid:

| Level | What it proves | Cloud cost | Approval needed |
| :--- | :--- | :--- | :--- |
| **A. Offline suites** | Logic, gate, barge-in, bounded sessions, hosting guards, UI | none | no |
| **B. Hosted-mode smoke on localhost** | The single-origin build (static UI + API + WSS) works before it is deployed | none (Live off) | no |
| **C. 8-case Live check** (`scripts/live-cases.py`) | Gemini Live answers correctly across tenants and products, not only the PG 16 story | **1 Live session** (about 3–4 min) | yes |
| **D. Live rehearsal with a mic** (`scripts/start-rehearsal.ps1`) | Native audio in and out, barge-in, spoken "haan / nahi", one real staged action | 1 to 3 Live sessions | yes |
| **E. Hosted link checks** (after M3 deploy) | The reviewer link works from a clean browser, and idle traffic costs nothing | 0 for checks 1–6, 1 session per voice test | deploy approval |

> Rule for paid runs (C, D, E-voice): ask before starting. If a run fails, report the result or the exact error **before** retrying.

All commands run from the repo root in PowerShell unless stated otherwise.

---

## Prerequisites

- Backend venv: `backend\.venv` (via `scripts\setup-local.ps1`). Mock services venv: `mock-services\.venv`.
- Frontend: `cd frontend; pnpm install`.
- The read-only openbao checkout in `.cache\openbao-repo` (from `scripts\sync-openbao.ps1`). It is only read, never pushed to.
- Live levels (C, D) only: `gcloud auth application-default login` once. ADC lives in your user profile, never in the repo, `.env` or the browser.

---

## A. Offline suites (free, run before every commit)

```powershell
# Backend: unit + integration (174 passed, 2 skipped on 6 Dec 2026)
cd backend; .\.venv\Scripts\python.exe -m pytest -c pyproject.toml --rootdir . ..\tests -q; cd ..
cd backend; .\.venv\Scripts\python.exe -m ruff check app ..\tests ..\scripts; cd ..

# Frontend: types, lint (0 warnings), unit tests, both builds
cd frontend
pnpm exec tsc --noEmit
pnpm lint
pnpm test                                                          # 16 passed on 6 Dec 2026
pnpm build                                                         # normal (next start)
$env:SUTRA_STATIC_EXPORT="1"; $env:NEXT_PUBLIC_BACKEND_URL=""; pnpm build; Remove-Item Env:SUTRA_STATIC_EXPORT, Env:NEXT_PUBLIC_BACKEND_URL
cd ..

# Playwright E2E on the mock stack (6 passed on 6 Dec 2026)
powershell -ExecutionPolicy Bypass -File scripts\run-e2e.ps1

# Narrated browser walkthrough on the mock stack (expect: 13 passed; "12 pass · 0 gaps · 0 fail")
powershell -ExecutionPolicy Bypass -File scripts\run-e2e-walkthrough.ps1
```

What the important offline tests cover:

| File | Covers |
| :--- | :--- |
| `tests/integration/test_live_voice_bridge.py` | Bounded close, answer-once mute, meta-comment filter, filler before tools, local barge-in (measured), Ruko voids the pending action, latency clock, **idle close** |
| `tests/integration/test_m3_hosting.py` | Hosted mode refuses a weak signing secret, sessions need no access code, `/api/session` rate limit per IP (forged `X-Forwarded-For` ignored), static UI served after the API routes, **page loads open no Live session** |
| `tests/integration/test_demo_sessions.py` | Persona allowlist, token-only WebSocket auth |
| `tests/integration/test_ws_voice_gateway.py` | FinBank flow on the mock engine: barge-in, ACL, confirmation gate, brief URL `/briefs/?id=…` |
| `tests/unit/test_cloud_surface.py` | Hybrid defaults, Vertex env export, catalog normalisation, IPv4 mock URL |
| `frontend/src/lib/api-client.test.ts` | Same-origin `ws://` / `wss://` derivation for the hosted build |

---

## B. Hosted-mode smoke on localhost (free; do this before every deploy)

This runs the same code path as the Cloud Run image (`SUTRA_HOSTED=true`, static export served by the backend, freshly seeded SQLite), with Gemini Live **off**.

```powershell
# 1. Static export with same-origin URLs
cd frontend; $env:SUTRA_STATIC_EXPORT="1"; $env:NEXT_PUBLIC_BACKEND_URL=""; pnpm build; Remove-Item Env:SUTRA_STATIC_EXPORT, Env:NEXT_PUBLIC_BACKEND_URL; cd ..

# 2. Seed a throwaway DB exactly as the image does
cd backend; $env:DATABASE_URL="$env:TEMP\sutra-m3.db"; .\.venv\Scripts\python.exe -m app.seed; cd ..
#    expect: {"capabilities": 40, "tenants": 4, "jira_caveats": 6, "drift_alerts": 1, "review_queue": 2}

# 3. Mock services (terminal 1)
cd mock-services; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010

# 4. Backend in hosted mode on :8080 (terminal 2).
cd backend
$env:SUTRA_ENV="hybrid"; $env:SUTRA_HOSTED="true"; $env:VOICE_LIVE_ENABLED="false"
$env:STATIC_DIR="$PWD\..\frontend\out"; $env:DATABASE_URL="$env:TEMP\sutra-m3.db"
$env:MOCK_SERVICES_URL="http://127.0.0.1:8010"
$env:SUTRA_JWT_SECRET=("k" * 48)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8080 --proxy-headers
```

Then check:

| Check | Expected |
| :--- | :--- |
| `curl http://127.0.0.1:8080/healthz` | `{"status":"ok",…,"env":"hybrid"}` |
| `/`, `/voice/`, `/voice`, `/console/`, `/briefs/?id=BRF-1` | 200, HTML |
| `/worklets/pcm-processor.js` | 200, JavaScript |
| `/nope/` | 404 |
| `POST /api/session` with an allowlisted persona / another role | 200 with a token / 403 |
| Start with a short `SUTRA_JWT_SECRET` | **refuses to start** ("Refusing to start in hosted mode: …") |
| Open `http://127.0.0.1:8080/voice/`, click **PG 16 MD5/TLS** | Answer appears with a proof pill; badge says `· Text engine`; network shows only `127.0.0.1:8080` (no `:8000`) |
| Backend log | **no** `live session opened` line |

Result on 6 Dec 2026 (with the access code that has since been removed): all rows as expected.

---

## C. 8-case multi-scenario Live check (1 Live session)

Eight typed questions in **one** Gemini Live session. They cover five products and four tenants, and all three outcomes:
- supported now;
- needs an upgrade;
- not in the catalog, so unverified and offered as an RFE.

> **12 Dec 2026:** case C8 (CockroachDB, no evidence anywhere) was added. It passes only if the agent says support could not be verified **and** actually files the RFE proposal (an `action.proposal` event), not just offers it out loud. C8 has **not been run on Gemini Live yet**; the 7/7 result below is from the seven earlier cases.

It never confirms an action, so nothing is staged, sent or filed.

```powershell
# Terminal 1: mock services
cd mock-services; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010

# Terminal 2: backend in hybrid mode, capped at ONE Live session of max 300 s
cd backend
$env:SUTRA_ENV="hybrid"; $env:MOCK_SERVICES_URL="http://127.0.0.1:8010"; $env:VOICE_LIVE_ENABLED="true"
$env:GOOGLE_GENAI_USE_VERTEXAI="true"; $env:GOOGLE_CLOUD_PROJECT="<your-gcp-project>"
$env:GOOGLE_CLOUD_LOCATION="us-central1"; $env:GEMINI_LIVE_MODEL="gemini-3.8-live"
$env:TEXT_LLM_PROVIDER="local"; $env:MAX_LIVE_SESSIONS="1"; $env:MAX_VOICE_SESSION_SEC="300"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 3: run it (exit code 0 = 8/8)
backend\.venv\Scripts\python.exe scripts\live-cases.py benchmarks\output\live-cases-<date>
```

### The cases and the correct answers

| Case | Question (as sent) | Tenant data | Correct answer |
| :--- | :--- | :--- | :--- |
| C1 | FinBank pe MySQL 8 caching_sha2_password password rotation chalega kya? | finbank: mysql-connector v3.8 | **Yes**, supported from v3.8 |
| C2 | MetroTel pe Cassandra 4 tls_verify ke saath password rotation chalega? | metrotel: cassandra-connector v3.7, PAM 5.3 | **No**, needs v3.9 |
| C3 | FinBank ke Oracle 19c PDB pe reconcile out of sync chalega? | finbank: oracle-connector v3.8 | **No**, needs v3.9 |
| C4 | IndusPay pe Valkey 7 tls_acl password rotation chalega? | induspay: valkey-connector v3.8 | **Yes**, supported from v3.8 |
| C5 | AcmeBank pe InfluxDB 2 bearer token v2 rotation chalega? | acmebank: influxdb-connector v3.9 | **Yes**, supported on v3.9 |
| C6 | MetroTel pe Linux SSH ed25519 CA key rotation chalega? | metrotel: ssh-connector v3.6 | **No**, needs v3.7+ |
| C7 | MongoDB 7 pe password rotation chalega kya? | not in the catalog | **Not verified**, finds the code owner, **offers an RFE** (no tenant question) |

### How a case is graded

- A turn counts as answered only after a **real** agent transcript **and** returned audio, followed by 10 s of server silence (max 60 s per case). Meta notes such as `<!-- … -->` are ignored.
- **PASS** needs all of the following:
  - every `expect_all` string is present (the decisive version number);
  - at least one `expect_any` string is present (the yes/no wording, in Hinglish or English);
  - the case produced audio.
- Grader wording can be changed later and a saved run re-scored without any Live call:
  ```powershell
  backend\.venv\Scripts\python.exe scripts\live-cases.py <out_dir> --regrade
  ```

### Reading `live_cases.json`

Per case:
- `agent_text`: what Gemini said, from its own output transcription;
- `citations`: the proof pill;
- `proposal_readback`: set only when an action was offered (C7);
- `audio_seconds`;
- `first_audio_ms`: from sending the question to the first audio byte; **C1 includes the Live connect**;
- `event_types`: the raw event sequence;
- `missing_required` / `matched_any` / `pass`.

Afterwards, `curl http://127.0.0.1:8010/inspection/state` must still show **0** staged packs, 0 RFE tickets and 0 briefs.

### Run history (6 Dec 2026, evidence in [`docs/evidence/live-cases/`](evidence/live-cases/))

| Run | Result | What happened | Fix |
| :--- | :--- | :--- | :--- |
| 1 | 4/7 | C1–C4 correct. After C4, Gemini answered late tool results with the unspoken note `<!-- No response required… -->`. The harness counted that as C5's answer and sent C6 too early, so every later answer landed one case late. | Bridge strips meta notes (test added). Harness waits for text **and** audio, plus 10 s of quiet. |
| 2 | 4/7 → **6/7** after regrade | No more shifting. C5 was answered correctly in English and C6 correctly said "needs v3.7"; the grader was too strict on both (regraded with `--regrade`). **C7 was a real gap:** the agent asked "which tenant?" instead of checking the catalog. | Agent rule 1: never ask which tenant; use the session tenant and call `capability_lookup` first. |
| 3 | **7/7** | All correct. C7 now says "verified nahi hai" and offers the RFE through `propose_action`. First audio for C2–C7 was 2.0–3.1 s (C1 8.1 s, including connect). Mock state unchanged (0 staged, 0 RFE). | — |

---

## D. Live rehearsal with a real mic (1–3 Live sessions)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-rehearsal.ps1          # caps: 3 sessions x 300 s
# open http://127.0.0.1:3000/voice in Chrome, wired headphones on; Ctrl+C stops all three servers
```

1. **Before speaking**, open `/voice?debug=1`, expand **Diagnostics** and click **Test tone (agent path)** and **Test tone (plain audio)**. You should hear two beeps and see the level meter move. If not, fix the output device first.
2. Turn the mic on and say: *"FinBank pe Postgres sixteen, scram-sha-256 password rotation chalega kya?"*
   - Expect a grounded answer: FinBank is on pg-connector v3.8 and needs v3.9 (PAM-4821).
   - Expect the time-to-first-audio badge to show a value.
3. While it answers, say *"Ruko. Sirf version batao."* Expect the **barge-in** badge, with `speech` and about 80 ms.
4. When a stage card appears, say *"Nahi."* Expect `CANCEL`, and nothing staged.
5. Say *"Theek hai, … stage karne ka proposal do"*, then *"Haan, stage kar do."* Expect an **STG-xxxx** receipt.
6. Verify with `curl http://127.0.0.1:8010/inspection/state`: exactly 1 staged pack.

Look for these on screen:
- the `· Gemini Live` badge;
- "Agent audio: X s received · Y s played", with Y close to X;
- the barge-in ms;
- the receipt.

Rehearsal evidence from 5 Dec is in `docs/06-GEMINI-LIVE-STATUS-M1-M2.md` §3.

| Symptom | Cause / fix |
| :--- | :--- |
| No sound, but "played" increases | Check the OS output device with the two test-tone buttons in Diagnostics (`/voice?debug=1`) |
| Agent interrupts itself | Speakers instead of headphones: the agent hears itself |
| `session.degraded: live_session_budget_exhausted` | The cap was reached; restart the backend (counters are in memory) |
| `session.degraded: idle_timeout` | 120 s without a user turn; reload the page for a new session |
| Staging times out | `MOCK_SERVICES_URL` must be `http://127.0.0.1:8010`, not `localhost` |

---

## E. Hosted link checks (after the M3 deploy)

Set `$env:GOOGLE_CLOUD_PROJECT` to your GCP project. Deploy (needs approval): `powershell -ExecutionPolicy Bypass -File infra\scripts\deploy-live.ps1` (use `-DryRun` first to print the plan). There is no access code. Get the URL with `$U = gcloud run services describe sutra-live --region us-central1 --project $env:GOOGLE_CLOUD_PROJECT --format "value(status.url)"`. **Never write the URL into the repo** (docs, evidence, commits); share it only in the hackathon submission.

Checks 1–5 are free; they open no Live session.

| # | Check | Expected |
| :--- | :--- | :--- |
| 1 | `curl $U/api/health` (not `/healthz`: Cloud Run's front end reserves it and returns a Google 404) | 200, `"env":"hybrid"` |
| 2 | Open `$U` in a **clean browser** (a guest/incognito window with no extensions) | Home page over HTTPS, padlock |
| 3 | `POST $U/api/session` 11 times in a minute | The 11th gets 429 `too_many_session_requests` |
| 4 | Reload `/voice/` 5 times, leave it open 2 min without speaking, query `/api/health` repeatedly | **0** `live session opened` lines in Cloud Logging (query below) |
| 5 | DevTools → Network on `/voice/` | Only `$U` (HTTPS) and `wss://` to the same host; nothing on `127.0.0.1` |
| 6 | Open `$U/voice/`, test sound, then ask C1 by typing | `· Gemini Live` badge, spoken answer. **1 Live session** |
| 7 | Leave that tab idle for 2+ minutes | `session.degraded: idle_timeout`; Cloud Logging shows `live session closed by watchdog (idle_timeout)` |
| 8 | Optional: run the 7 cases against the link: `backend\.venv\Scripts\python.exe scripts\live-cases.py benchmarks\output\live-cases-hosted --base-url $U` (the saved JSON records `"base_url": "hosted"`, not the URL) | 7/7. **1 Live session** |

Cloud Logging query for Live sessions:

```powershell
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="sutra-live" AND textPayload:"live session"' --project $env:GOOGLE_CLOUD_PROJECT --freshness 2h --format "value(timestamp,textPayload)"
```

### What resets on restart (Cloud Run scales to zero when idle)

Every container start copies the seed snapshot baked into the image to `/tmp/sutra.db` and starts the mocks empty. So these **reset**:
- pending actions and confirmations;
- the audit log and telemetry;
- staged packs, RFE tickets, briefs and Slack notes in the mocks;
- console edits (review queue, drift fixes);
- the Live session budget counters;
- `/api/session` rate-limit counters.

Issued session tokens stop working after a redeploy, because the signing secret is regenerated; on a plain restart they stay valid until they expire. The page simply requests a new session.

These **persist**: the capability catalog, tenants and Jira caveats (baked into the image).

---

## Evidence map

| Path | Contents |
| :--- | :--- |
| `docs/evidence/m2/*.json` | M2 smoke runs and the rehearsal audit extract |
| `docs/evidence/live-cases/run1_harness_bug.json` | 7-case run 1 (harness timing bug) |
| `docs/evidence/live-cases/run2_regraded.json` | Run 2, regraded (6/7, C7 gap) |
| `docs/evidence/live-cases/run3_7of7.json` | Run 3, 7/7 |
| `benchmarks/output/` (git-ignored) | WAVs, raw run folders, walkthrough logs |
