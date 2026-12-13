# 02 — Mock-First Prototype Development Plan (Sprint 0 → Sprint 6)

This plan guides building the complete Sutra prototype **100% locally in Mock Mode (`SUTRA_ENV=mock`)** with **\$0.00 Google Cloud spend**, proving every feature, security guardrail, test suite, and reviewer feedback gate before switching `SUTRA_ENV=hybrid` and `SUTRA_ENV=gcp`.

> [!IMPORTANT]
> **Gemini Enterprise, status quo (12 Dec 2026): not registered.** This design document describes the planned Gemini Enterprise app (SSO, workspace chat). No such app exists on the project yet, so every Gemini Enterprise box, flow and "live integration" mention below is planned, not running. What runs is listed in the README under *Real vs. Permanent Mock Integration Boundaries*.

---

## 1. Target Monorepo Directory Structure

```text
D:\Sutra AI\
├── .gitignore
├── README.md
├── .env.example
├── 1795956530957-SutraIdeaSubmissionBWG.pdf    # Original hackathon submission (untouched)
├── Feedback.jpeg                               # Original reviewer feedback (untouched)
├── docs/                                       # Planning & runbook Markdown suite
│
├── backend/                                    # Python 3.12 (uv) FastAPI + ADK Decision Agent
│   ├── pyproject.toml
│   └── app/
│       ├── main.py                             # FastAPI entrypoint, mounts API + WS + optional mock-services
│       ├── core/
│       │   ├── config.py                       # Pydantic Settings (SUTRA_ENV, model IDs, TTLs, budgets)
│       │   ├── container.py                    # DI factory wiring mock vs hybrid vs gcp adapters
│       │   ├── auth.py                         # Signed JWT / Demo Role Switcher / Gemini Enterprise token parser
│       │   ├── acl.py                          # Layer 1: Pre-LLM role-based data projection
│       │   ├── dlp.py                          # Layer 2: Post-LLM output & TTS DLP scanner
│       │   ├── confirmation.py                 # Two-phase action state machine + Hinglish classifier
│       │   └── telemetry.py                    # TTFA, barge-in latency & ₹/query unit economics calculator
│       ├── ports/                              # Protocol interfaces (LLM, Voice, Stores, ActionClients)
│       ├── adapters/
│       │   ├── mock/
│       │   │   ├── llm_mock.py                 # Deterministic extractor + PR drift heuristic engine
│       │   │   ├── voice_mock.py               # Simulated Hinglish PCM16 voice + barge-in engine
│       │   │   ├── sqlite_store.py             # SQLite capability graph, drift, review, audit & pending_actions
│       │   │   ├── memory_vector.py            # Local trigram/cosine vector store
│       │   │   ├── local_artifacts.py          # Local disk brief/manifest store
│       │   │   └── action_http_clients.py      # Async httpx clients pointing to mock-services
│       │   └── gcp/
│       │       ├── gemini_vertex.py            # Gemini 4 Hydrogen / Neon / Embeddings via google-genai
│       │       ├── gemini_live_adk.py          # ADK Runner.run_live() + LiveRequestQueue adapter
│       │       ├── cloudsql_pgvector.py        # asyncpg + pgvector capability & vector store
│       │       ├── gcs_artifacts.py            # Cloud Storage brief & snapshot store
│       │       └── bigquery_telemetry.py       # BigQuery + Cloud Logging sink
│       ├── agent/
│       │   ├── decision_agent.py               # Sutra Decision Agent (ADK root agent + prompts)
│       │   ├── tools.py                        # All 8 ADK tools + propose_action helper
│       │   ├── knowledge_builder.py            # Repo/manifest/Jira ingestion + PR drift analyzer
│       │   └── codeowners.py                   # GitHub CODEOWNERS parser & glob matcher
│       └── api/
│           ├── ws_voice.py                     # Bidirectional PCM16 + control JSON WebSocket gateway
│           ├── console_routes.py               # Capabilities matrix, Drift alerts, Review queue, Metrics HUD
│           ├── webhook_routes.py               # GitHub PR merge webhook (HMAC + SHA idempotency)
│           └── brief_routes.py                 # Verified shareable brief retrieval (/api/briefs/{id})
│
├── mock-services/                              # Mock Enterprise Action Systems (separate FastAPI app/port 8010)
│   └── app/
│       ├── main.py                             # Staging Portal, Jira/RFE, Tenant CRM, Brief Mailer + Slack viewer
│       └── store.py                            # In-memory / SQLite inspection state for E2E assertions
│
├── frontend/                                   # Next.js (App Router, TypeScript, Tailwind, PWA)
│   ├── package.json
│   ├── public/
│   │   ├── manifest.json                       # PWA installability for mobile field engineers
│   │   └── worklets/pcm-processor.js           # AudioWorklet: 16kHz uplink + bandpass + 24kHz flushable playback
│   └── src/
│       ├── app/
│       │   ├── voice/page.tsx                  # Mobile Field/SE Voice UI (Slide 6 Left wireframe)
│       │   ├── console/page.tsx                # Engineering Governance Console (Slide 6 Right wireframe)
│       │   └── briefs/[id]/page.tsx            # Shareable Verified Compatibility Brief viewer
│       ├── components/
│       │   ├── VoiceMicOrb.tsx                 # Mic state, waveform, barge-in trigger, TTFA badge
│       │   ├── NoiseSimulatorToggle.tsx        # Server-room 65/70/75 dB noise mixer toggle for demos
│       │   ├── ConfirmationCard.tsx            # Spoken read-back card with Haan / Nahi controls
│       │   ├── ProofPill.tsx                   # Role-safe citation badge (manifest vs dev file:line)
│       │   ├── RoleSwitcherBanner.tsx          # Dev-only role switcher (Support vs Core Dev vs Security Lead)
│       │   ├── CapabilityMatrixTable.tsx       # PostgreSQL 16 / Oracle 19c v3.6-v3.9 matrix
│       │   ├── DriftAlertsPanel.tsx            # Drift alerts with Fix doc / Ignore actions
│       │   ├── ReviewQueuePanel.tsx            # PR updates + spoken field notes awaiting lead sign-off
│       │   └── LiveMetricsHud.tsx              # Queries, % resolved on-site, TTFA, 6 Indic langs, ₹/query
│       └── lib/
│           ├── ws-client.ts                    # Typed WebSocket + PCM binary framing client
│           └── api-client.ts                   # Typed REST client
│
├── fixtures/
│   ├── synthetic-enterprise/                   # Permanent mock/synthesized enterprise data (stays mocked in GCP!)
│   │   ├── tenants.json                        # FinBank (PAM 5.4, pg-connector v3.8), AcmeBank, etc.
│   │   ├── jira_caveats.json                   # Synthesized PAM-4821 & connector caveats anchored to OpenBao flags
│   │   ├── slack_threads.json                  # Synthesized engineering escalation threads
│   │   └── pr_drift_mutator.py                 # Generates realistic PR diffs on real OpenBao Go/MDX files
│   └── audio/                                  # Pre-generated Hinglish WAV fixtures + datacenter noise profiles
│
├── scripts/
│   └── sync-openbao.ps1                        # Sparse-checkout https://github.com/openbao/openbao -> .cache/openbao-repo/
│
├── .cache/                                     # Gitignored local clone of openbao/openbao (CODEOWNERS, plugins/database/*, builtin/logical/ssh/*, website/content/docs/secrets/*)
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── e2e/                                    # Playwright specs
│   └── benchmarks/                             # FB-01 (Noisy Hinglish), FB-02 (100-PR Drift), FB-03 (ACL Red-Team)
│
└── infra/
    ├── Dockerfile.backend
    ├── Dockerfile.frontend
    ├── cloudbuild.yaml
    └── scripts/
        ├── gcp-bootstrap.ps1
        ├── db-start-stop.ps1
        └── deploy-agent-engine.py
```

---

## 2. Sprint-by-Sprint Build Roadmap

### Sprint 0: Repository & Workstation Bootstrap
**Goal:** Establish a reproducible Python 3.12 + Node.js/Next.js + Playwright workspace in `D:\Sutra AI`.

**Tasks:**
1. Install Python 3.12 via `uv`: `uv python install 3.12`.
2. Initialize `backend/pyproject.toml` (`uv init --python 3.12`) with core dependencies (`fastapi`, `uvicorn[standard]`, `websockets`, `pydantic>=2`, `pydantic-settings`, `aiosqlite`, `httpx`, `google-adk`, `google-genai`, `pyyaml`, `python-multipart`) and dev dependencies (`pytest`, `pytest-asyncio`, `pytest-cov`, `ruff`, `mypy`, `numpy`).
3. Initialize `mock-services/pyproject.toml` (or share workspace `uv` env) with FastAPI + SQLite state.
4. Initialize `frontend/` with Next.js (TypeScript, Tailwind CSS, App Router) via `pnpm create next-app` (remembering Windows sandbox exception: run `pnpm add`/`install` with network access) and add `vitest`, `@testing-library/react`, `@playwright/test`.
5. Create `.env.example` with `SUTRA_ENV=mock`, port assignments (`8000` backend, `8010` mock-services, `3000` frontend), and placeholder GCP/model vars.

**Sprint 0 DoD Check:**
- `uv run --directory backend python -c "import fastapi, google.adk, pydantic; print('OK')"` succeeds.
- `uv run --directory backend pytest --version` and `pnpm --dir frontend exec playwright --version` succeed.

---

### Sprint 1: `openbao/openbao` Sparse Sync, Capability Graph & Permanent Mock Enterprise Systems
**Goal:** Sync the real **`openbao/openbao`** open-source PAM/secrets codebase into `.cache/openbao-repo/`, extract its real database & SSH connectors + `CODEOWNERS`, and seed the permanent `mock-services` (FinBank PAM 5.4, PostgreSQL 16 `scram-sha-256`, synthesized Jira `PAM-4821`, Slack, Staging Portal, Mailer).

**Tasks:**
1. Build `scripts/sync-openbao.ps1` (shallow sparse-checkout of `https://github.com/openbao/openbao` into `.cache/openbao-repo/`):
   - Pulls `CODEOWNERS`, `CHANGELOG.md`, `plugins/database/` (`postgresql/postgresql.go`, `postgresql/scram/scram.go`, `mysql/`, `cassandra/`, `redis/`, `valkey/`), `builtin/logical/ssh/`, `website/content/docs/secrets/databases/`, and `website/content/docs/secrets/ssh/`.
   - Optionally connects to a team-owned GitHub fork of `openbao/openbao` for live PR-merge webhook testing.
2. Author `fixtures/synthetic-enterprise/` anchored to real OpenBao identifiers:
   - `tenants.json`: `FinBank` (`PAM 5.4`, running older `pg-connector v3.8` / `oracle-connector v3.8` while `v3.9` carries the `scram-sha-256` / capability update).
   - `jira_caveats.json`: Synthesized `PAM-4821` (with public summary + restricted `internal_notes` referencing real OpenBao `plugins/database/postgresql/scram/scram.go`) and connector caveats.
   - `slack_threads.json`: Synthesized support/dev threads.
   - `pr_drift_mutator.py`: Deterministic generator producing realistic PR diffs across real `openbao/openbao` Go plugins and `.mdx` docs for `FB-02` scale testing.
3. Build `mock-services/` FastAPI server (`http://localhost:8010` — **stays mocked in `mock`, `hybrid`, and `gcp`**):
   - `POST /staging/stage-pack` (records staged packs, validates payload, returns deployment receipt)
   - `POST /jira/tickets` & `GET /jira/caveats` (returns `PAM-4821` with both `summary_public` and restricted `internal_notes`)
   - `GET /tenants/{tenant_id}` (returns `FinBank` on `PAM 5.4` with `pg-connector: v3.8`, `oracle-connector: v3.8`)
   - `POST /mailer/briefs` & `POST /slack/notify` + `GET /inspection/state` (test inspection endpoint to assert exact outgoing calls and zero unconfirmed leaks).
4. Implement `SQLiteCapabilityStore` + idempotent DB schema migration + CLI seed/sync script (`uv run python -m app.seed`).

**Sprint 1 DoD Check:**
- `.\scripts\sync-openbao.ps1` completes cleanly and `.cache/openbao-repo/plugins/database/postgresql/scram/scram.go` exists locally.
- Seed script ingests OpenBao capabilities + synthesized Jira/tenants into SQLite cleanly on repeated runs without duplicates.
- Querying `GET http://localhost:8010/tenants/finbank` returns `pg-connector: v3.8`.

---

### Sprint 2: Security Core — RBAC/ACL Projections, DLP Guardrail & Spoken Confirmation Gate
**Goal:** Build and 100%-unit-test all security and governance invariants before building agent or UI flows.

**Tasks:**
1. Implement `backend/app/core/auth.py` (`UserContext` extracted from signed JWT or dev-mode `X-Sutra-Demo-Token`—never from LLM arguments).
2. Implement `backend/app/core/acl.py`:
   - `project_capability_record(record, user_ctx)`
   - `project_jira_caveat(caveat, user_ctx)`
   - `assert_console_permission(user_ctx, resource)` (raises `403` for non-devs on code provenance/drift internals and non-leads on review approval).
3. Implement `backend/app/core/dlp.py`:
   - Deterministic regex + path-prefix + code-block scanner for outbound text, TTS strings, and rendered compatibility briefs when `user_ctx.role` is non-dev.
   - Emits `acl_blocked` audit records on detection.
4. Implement `backend/app/core/confirmation.py`:
   - `ConfirmationGate.propose(...)` → canonical JSON `SHA-256` hash + 90s TTL `PendingAction`.
   - `ConfirmationGate.classify_utterance(text)` → Hinglish/Hindi/English intent (`CONFIRM` / `CANCEL` / `AMBIGUOUS`).
   - `ConfirmationGate.consume_for_execution(action_id, session_id, user_id, payload)` → atomic single-use transition `CONFIRMED → EXECUTED`, rejecting expired, unconfirmed, cancelled, cross-user, or payload-tampered calls.

**Sprint 2 DoD Check:**
- `uv run pytest tests/unit/test_acl.py tests/unit/test_dlp.py tests/unit/test_confirmation_gate.py --cov=app.core` passes with **100% coverage** on `acl.py`, `dlp.py`, and `confirmation.py`.

---

### Sprint 3: Sutra Decision Agent (8 Tools), Knowledge Builder & PR-Drift Engine
**Goal:** Implement the complete ADK agent toolset and the offline PR-drift & 2-way learn pipeline using `MockLLMProvider`.

**Tasks:**
1. Implement all 8 ADK tools + `propose_action` in `backend/app/agent/tools.py`:
   - `capability_lookup`, `tenant_pack_check`, `search_knowledge`, `find_code_owner`, `save_field_note`, plus gated `stage_pack`, `send_compat_brief`, `create_rfe_ticket`.
2. Implement `backend/app/agent/codeowners.py` supporting exact file paths, directory prefixes, wildcards (`*.go`), and fallback owners.
3. Implement `backend/app/agent/knowledge_builder.py`:
   - Full repo/manifest parser extracting `CapabilityRecord` rows with `trust_score` and `code_provenance_json`.
   - PR diff-vs-doc drift detector (`analyze_pr_diff(diff_text, changed_docs, manifests)`):
     - In `mock` mode: deterministic AST/YAML/version-gate extractor comparing code version/auth predicates against Markdown claims.
     - In `hybrid`/`gcp` mode: calls Gemini 4 Neon (`GEMINI_FAST_MODEL`) with structured JSON output schema, falling back to deterministic verification on manifest keys.
   - Webhook handler (`POST /api/webhooks/github/pr`) with HMAC verification (optional in local mock) + `(pr_number, commit_sha)` idempotency.
4. Implement Console REST endpoints (`/api/console/capabilities`, `/api/console/drift`, `/api/console/drift/{id}/fix`, `/api/console/review-queue`, `/api/console/review-queue/{id}/approve`, `/api/console/metrics`) and Shareable Brief endpoint (`/api/briefs/{id}`).

**Sprint 3 DoD Check:**
- Calling `stage_pack` or `send_compat_brief` directly without confirmation returns `CONFIRMATION_REQUIRED`.
- Simulating a PR webhook changing Oracle `min_version` from `v3.8` to `v3.9` generates a `drift_alerts` entry; replaying the same webhook creates zero duplicates.
- Saving a spoken field note puts it in `review_queue`, invisible to `capability_lookup` until approved by `security_lead`.

---

### Sprint 4: Bidirectional Voice Gateway & Mock Hinglish/Noise Simulator
**Goal:** Implement the WebSocket PCM16 streaming gateway, barge-in cancellation, TTFA/barge-in telemetry, and deterministic Mock Voice engine.

**Tasks:**
1. Implement `backend/app/api/ws_voice.py`:
   - Accepts binary PCM16 16kHz frames and JSON control messages (`session.start`, `audio.vad_speech_start`, `text.utterance`, `action.confirm_ui`).
   - Streams back binary PCM16 24kHz audio + JSON events (`transcript.*`, `agent.barge_in`, `proof.citation`, `action.proposal`, `action.result`, `metrics.turn`).
   - Measures exact `ttfa_ms` (end of user utterance/VAD → first outbound audio byte) and `barge_in_cancel_ms` (receipt of `audio.vad_speech_start` → outbound audio stream halt).
2. Implement `MockLiveVoiceProvider` (`backend/app/adapters/mock/voice_mock.py`):
   - Parses incoming Hinglish/Hindi/English utterances (or synthetic WAV/energy-framed test audio), extracts entities (`product`, `auth_mode`, `tenant`), invokes the real Sutra 8-tool pipeline (never bypassing ACLs or confirmation gates!), synthesizes valid 24kHz PCM16 audio frames (using local sine/formant speech-cadence tone or pre-baked WAV fixtures so browser WebAudio playback works genuinely!), and responds cleanly to mid-sentence barge-in interrupts.
3. Implement `backend/app/core/telemetry.py` computing live HUD stats (`total_queries`, `resolved_onsite_pct`, `p50_ttfa_ms`, `p95_ttfa_ms`, `languages_active`, `avg_cost_inr`, `estimated_monthly_savings_inr`).

**Sprint 4 DoD Check:**
- Automated WebSocket test streams binary PCM16 audio, triggers `audio.vad_speech_start` mid-response, verifies outbound audio halts in `< 50 ms` locally, switches context to `scram-sha-256`, and receives a role-safe proof citation + confirmation proposal.

---

### Sprint 5: Next.js PWA Mobile Voice UI & Governance Console
**Goal:** Build the exact dual-surface UX shown in Slide 6 of the submission deck plus shareable briefs and demo utilities.

**Tasks:**
1. **`/voice` (Field / Support Mobile PWA):**
   - Header: `Sutra · Hinglish · FinBank (PAM 5.4)` + live `0.7 s audio` TTFA pill + Role Switcher badge (dev-only).
   - `public/worklets/pcm-processor.js`: captures mic with `noiseSuppression`, `echoCancellation`, `autoGainControl`, optional 300–3400 Hz server-room bandpass toggle, downsamples to 16kHz PCM16, and provides an instant `flush()` method on `barge_in`.
   - `NoiseSimulatorToggle`: mixes bundled server-room ambient WAV noise into the test stream so judges can hear/see noise resilience live.
   - Live transcript bubbles (`User` Hinglish + `Sutra` response), Proof pill (`pg-connector v3.9 · Jira PAM-4821`), Confirmation Card (`Stage pg-connector v3.9 on FinBank-Staging + email matrix` with `Haan` / `Nahi` buttons and spoken confirmation indicator), and clickable link to generated `/briefs/[id]`.
2. **`/console` (Engineering & Governance Console):**
   - Tab 1 — **Capabilities:** Interactive matrix (`PostgreSQL 16`, `Oracle 19c`, `SSH`, etc. across `v3.6`–`v3.9` with `✓` / `✗` / caveat badges) + role-aware provenance banner (shows release manifest to Support; `plugins/database/postgresql/scram/scram.go:<line>` to Core Dev).
   - Tab 2 — **Drift:** Open PR doc-code drift alerts with `Fix doc` and `Ignore` buttons (Role-gated to Devs/Leads).
   - Tab 3 — **Review queue:** Pending PR connector updates & spoken field notes with Trust Score and Lead `Approve` / `Reject` buttons (Role-gated to `security_lead`).
   - Tab 4 — **Metrics:** Live HUD (`queries today`, `% resolved on-site`, `p50/p95 first audio`, `6 Indic languages`, `₹/query` & `28× ROI` tracker).
3. **`/briefs/[id]` (Shareable Verified Compatibility Brief):**
   - Clean client-ready summary card showing Tenant, Product/Auth verdict, Release Manifest Proof, Active Jira Caveats, Staged Pack status, and Timestamp/Audit ID—guaranteed free of raw source paths.

**Sprint 5 DoD Check:**
- `pnpm --dir frontend test` (Vitest component tests) and `pnpm --dir frontend build` succeed with zero TypeScript errors.

---

### Sprint 6: Full Test Suite, Reviewer Feedback Benchmarks & GCP/Gemini Enterprise Swap
**Goal:** Pass every unit, integration, Playwright E2E, and Feedback Validation gate in Mock Mode, then execute Hybrid (`SUTRA_ENV=hybrid`) and GCP (`SUTRA_ENV=gcp`) cutover.

**Tasks:**
1. Run complete Mock Mode verification (`pytest`, `vitest`, `playwright test`, `FB-03` ACL Red-Team, `FB-04` Confirmation Gate edge cases, `FB-02` 100-PR Drift benchmark in deterministic mode, `FB-01` gateway latency budget test).
2. Switch to `SUTRA_ENV=hybrid` using colleague's Vertex AI / Gemini API access (~$5 spend) and execute `FB-01` (live Gemini Live noisy Hinglish benchmark) and `FB-02` (live Gemini 4 Neon 100-PR drift benchmark), recording actual measured TTFA, F1, and ₹/query numbers.
3. Follow [04-GCP-AND-GEMINI-ENTERPRISE-INTEGRATION.md](04-GCP-AND-GEMINI-ENTERPRISE-INTEGRATION.md) to deploy to Cloud Run, Cloud SQL, GCS, BigQuery, Vertex AI Agent Engine, and register in Gemini Enterprise. **Note:** `mock-services` (Jira, Slack, Tenant CRM, Staging Portal, Brief Mailer) deploys as `sutra-mock-services` on Cloud Run and intentionally stays mocked throughout the prototype and live demo—only `openbao/openbao` Git sync, Google Cloud, and Gemini Enterprise are live integrations.

**Sprint 6 DoD Check:**
- All test gates in [03-TEST-AND-FEEDBACK-VALIDATION-PLAN.md](03-TEST-AND-FEEDBACK-VALIDATION-PLAN.md) pass and generate evidence reports.
- Live E2E smoke test succeeds on Cloud Run + Gemini Enterprise chat UI.
