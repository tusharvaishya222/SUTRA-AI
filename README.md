# Sutra — Code Truth & Live Ops, Speaking Your Team's Language

**Hackathon Track:** Build with Google Gemini (YourStory × Google Cloud × Hack2Skill)  
**Problem Statement:** PS 01 – Voice-Powered Enterprise Knowledge & Decision Agent  
**Team:** Solution Explorers (Team Lead: Mohit Shahdadpuri)

---

## Current Status (12 Dec 2026)

**Submission:** *Gemini Live and an ADK agent on Vertex AI Agent Engine, hosted on Google Cloud, with mocked enterprise actions* (first deadline **6 Dec 2026, 11:59 p.m. IST**; the submission reopened on **12 Dec 2026**).

| Milestone | Status |
| :--- | :--- |
| **M1** Offline hardening: hybrid mode, server-issued sessions, bounded Live sessions, playback path | ✅ Done |
| **M2** Gemini Live (`gemini-3.8-live`, Vertex AI `us-central1`) smoke tests + real-mic FinBank rehearsal | ✅ Done |
| **M3** Cloud Run hosting (`sutra-live`, one HTTPS/WSS reviewer link) | ✅ Done |
| **M4** Budget/billing verification | ✅ Done (budget alerts at 25/50/75%; spend covered by credits) |
| **Agent Engine** Sutra Decision Agent (ADK) deployed to Vertex AI Agent Engine | ✅ Done (role check passes for 3 identities) |
| **Gemini Enterprise** app registration | ❌ **Status quo: not registered.** No Gemini Enterprise app on the project, so no Gemini Enterprise chat UI or SSO |
| Demo recording (1–2 min) | ⏳ Pending |
| Hackathon submission | ⏳ Pending |

Measured in the M2 rehearsal: median **1.7 s** to first audio, barge-in flush **~80 ms**, *"Haan"* staged exactly one mocked pack, *"Nahi"* blocked execution. A 7-case check across 5 products and 4 tenants passed **7/7** on Gemini Live (6 Dec); an 8th case for the honest "can't verify, file an RFE?" answer was added on 12 Dec and has not been run live yet. Details, evidence and the pending checklists are in [docs/06-GEMINI-LIVE-STATUS-M1-M2.md](docs/06-GEMINI-LIVE-STATUS-M1-M2.md); how to test everything is in [docs/07-TESTING-GUIDE.md](docs/07-TESTING-GUIDE.md).

**Agent Engine (6 Dec):** the same ADK Decision Agent runs on Vertex AI Agent Engine (`us-central1`, chat model `gemini-3.5-flash`). Its 7 tools call the Cloud Run backend (`POST /api/agent-tools/*`) with a key from Secret Manager. The backend maps the platform's user id to a role from its own directory and applies the same ACL projection, DLP and confirmation gate as the voice path. `infra/scripts/agent-engine-smoke.py` asks one question as three users: the core developer gets `file:line` provenance, the support engineer gets the same verdict without it, and an unknown user is refused.

The phase plan below is the original design. What actually runs is in the table under *Real vs. Permanent Mock Integration Boundaries*.

---

## What Sutra Solves

Public product documentation lags behind releases and omits critical edge cases. When support, field engineers, or SEs are on live customer calls or in noisy server rooms, they cannot read proprietary repositories or stitch together Jira caveats and tenant state—so they escalate to core developers, stalling fixes, PoCs, and cutovers.

**Sutra** turns a company's product codebase, manifests, Jira caveats, and live tenant deployment state into a **hands-free, vernacular (Hinglish / Hindi / English) voice decision agent** with role-safe citations and confirmation-gated on-the-spot actions:

1. **Zero-Doc Code Truth:** Extracts a deterministic `feature × version × config × capability` matrix directly from repos, manifests, Jira, and Slack, and re-syncs automatically on every PR merge.
2. **Multi-Source, Drift-Aware Synthesis:** Fuses capability graph truth, active Jira caveats, and client tenant state (e.g., PostgreSQL 16 + `scram-sha-256` + Jira `PAM-4821` + FinBank `v3.8`).
3. **Strict Role-Safe Provenance (Zero Raw Code Leak):** Support and field engineers receive release manifest citations (`pg-connector v3.9 · Jira PAM-4821`); authorized core developers receive `file:line` provenance (`internal/builtin/database/postgresql/scram/scram.go:41` and `internal/builtin/database/postgresql/postgresql.go:131`).
4. **Spoken Read-Back Action Gate:** Never mutates external systems without an explicit spoken confirmation (`"Haan"`) matching a server-side `pending_actions` proposal before staging packs, emailing verified compatibility briefs, or routing CODEOWNERS RFEs.

---

## Target Open-Source Codebase & Integration Scope

Sutra syncs real source code, documentation, `CODEOWNERS`, and release tags from **`openbao/openbao`** ([github.com/openbao/openbao](https://github.com/openbao/openbao), MPL-2.0 — Linux Foundation open-source PAM / secrets & database credential rotation engine, with optional companion `openbao/openbao-plugins`):

- **Real PostgreSQL & SCRAM Rotation Code:** `internal/builtin/database/postgresql/postgresql.go` and `internal/builtin/database/postgresql/scram/scram.go` (actual `password_authentication="scram-sha-256"` client-side hashing & rotation logic).
- **Additional Real Connectors:** `internal/builtin/database/mysql/`, `internal/builtin/database/cassandra/`, `internal/builtin/database/valkey/`, `internal/builtin/database/influxdb/`, and `internal/builtin/logical/ssh/` (SSH OTP & key/certificate rotation).
- **Real In-Repo Docs for Authentic Drift Detection:** `website/content/docs/secrets/databases/` and `website/content/docs/secrets/ssh/` (MDX documentation compared directly against Go plugin behavior).
- **Real Governance Files:** Root `CODEOWNERS` and `openbao/openbao` release tags (`openbao/openbao/releases`).
- **Sync Mechanism:** Shallow sparse checkout into `.cache/openbao-repo/` (gitignored) via `scripts/sync-openbao.ps1`, plus live GitHub fork/PR webhook support for PR-merge drift demos.

### Real vs. Permanent Mock Integration Boundaries

| Integration / System | Prototype & Hackathon Status | Implementation Details |
| :--- | :---: | :--- |
| **`openbao/openbao` Codebase & GitHub PRs** | **Real** | Local sparse checkout + GitHub repo/fork PR webhook events. |
| **Google Cloud Platform** | **Real** | Gemini Live (`gemini-3.8-live`) via ADK on Vertex AI, Vertex AI Agent Engine (ADK Decision Agent, `gemini-3.5-flash`), Cloud Run, Secret Manager, Cloud Build, Artifact Registry. **Not used:** Cloud SQL, BigQuery, Gemini embeddings; text extraction and drift run on deterministic local rules (`TEXT_LLM_PROVIDER=local`). |
| **Gemini Enterprise** | **Status quo: not registered** | The Agent Engine agent and the backend's user-to-role directory (`GEMINI_ENTERPRISE_ROLE_MAP`) are ready for a Gemini Enterprise app, but no app exists on the project, so there is no Gemini Enterprise chat surface or SSO yet. |
| **Jira / ServiceNow (Caveats & RFEs)** | **Permanent Mock** | Synthesized `PAM-4821` & connector caveats anchored to real `openbao/openbao` flags, served via `mock-services`. |
| **Slack Threads & Alerts** | **Permanent Mock** | Synthesized engineering threads & webhook alert viewer in `mock-services`. |
| **CRM & Tenant Entitlements DB** | **Permanent Mock** | Synthesized tenant deployments (e.g., `FinBank` running older OpenBao `postgresql` plugin release) in `mock-services`. |
| **Release & Staging Portal** | **Permanent Mock** | Stateful staging endpoint in `mock-services` recording confirmed `stage_pack` deployments. |
| **Brief Mailer** | **Permanent Mock** | Outbound briefs are captured by `mock-services` and viewable at `/briefs?id=<BRIEF_ID>`. |

---

## Execution Strategy: Mock-First → Hybrid → GCP & Gemini Enterprise

> Gemini Enterprise is part of the original plan only. **Status quo (12 Dec 2026): not registered**; the phases that actually ran end at Cloud Run + Vertex AI Agent Engine (phase 3 below).

To maximize velocity and protect the **\$100 Google Cloud credit pool**, development is strictly phased:

1. **Phase 1 — Local Mock Mode (`SUTRA_ENV=mock`, \$0.00 Cloud Spend):** Build and test 100% of the architecture locally using Hexagonal Ports & Adapters—FastAPI WebSocket Voice Gateway, Google ADK Decision Agent, deterministic Capability Graph (SQLite), Mock LLM / Mock Voice PCM simulator, Mock Enterprise Action APIs (Staging Portal, Jira, Tenant CRM, Mailer/Slack), Next.js PWA Voice UI, and Sutra Governance Console.
2. **Phase 2 — Hybrid Validation (`SUTRA_ENV=hybrid`, ~\$5–\$10 Spend):** Keep local apps, the database and mock enterprise APIs, and enable **Vertex AI / Gemini Live (`gemini-3.8-live`)**. Opt in to Vertex with `TEXT_LLM_PROVIDER=vertex` to use the configured code and fast models (`GEMINI_CODE_MODEL` and `GEMINI_FAST_MODEL`).
3. **Phase 3 — Cloud Run + Agent Engine (`SUTRA_ENV=hybrid`/`gcp`):** Hosted single-origin **Cloud Run** (`sutra-live`) + **Vertex AI Agent Engine** deployment (`deploy-agent-engine.py`, using `gemini-3.5-flash`), with **Secret Manager**, **Cloud Build**, and **Artifact Registry**.

---

## Planning Documentation Suite

| Document | Purpose |
| :--- | :--- |
| [01-ARCHITECTURE-AND-DESIGN.md](docs/01-ARCHITECTURE-AND-DESIGN.md) | System architecture, Mermaid diagrams, Hexagonal ports/adapters, SQL schemas, RBAC/ACL & DLP design, two-phase confirmation state machine, WebSocket PCM protocol, and all ADK tool contracts. |
| [02-MOCK-FIRST-DEV-PLAN.md](docs/02-MOCK-FIRST-DEV-PLAN.md) | Monorepo structure, `openbao/openbao` sparse-sync & synthesized enterprise fixtures, Sprint 0–6 build roadmap, and per-sprint Definition of Done (DoD) commands on Windows. |
| [03-TEST-AND-FEEDBACK-VALIDATION-PLAN.md](docs/03-TEST-AND-FEEDBACK-VALIDATION-PLAN.md) | Unit, Integration, Playwright E2E test suites, plus the dedicated **Reviewer Feedback Validation Matrix** (sub-second noisy Hinglish, 100-PR drift at scale, strict ACL red-teaming, spoken confirmation edge cases). |
| [04-GCP-AND-GEMINI-ENTERPRISE-INTEGRATION.md](docs/04-GCP-AND-GEMINI-ENTERPRISE-INTEGRATION.md) | Colleague IAM & budget setup for the \$100 GCP credits, cost-guard playbook, `gcloud` provisioning, Vertex AI Agent Engine deployment, and Gemini Enterprise registration. |
| [06-GEMINI-LIVE-STATUS-M1-M2.md](docs/06-GEMINI-LIVE-STATUS-M1-M2.md) | Current scope, measured Gemini Live results, rehearsal steps, M3 hosting and M4 billing evidence, and remaining handoff, recording and submission tasks. |
| [07-TESTING-GUIDE.md](docs/07-TESTING-GUIDE.md) | **How to test:** offline suites, hosted-mode smoke, the 8-case multi-tenant Gemini Live check (7/7 on the first seven; C8 not run live yet), the mic rehearsal, and the hosted-link checklist (M3). |
| [08-DEMO-VIDEO-SCRIPT.md](docs/08-DEMO-VIDEO-SCRIPT.md) | **Demo video:** scene-by-scene 1–2 minute script that matches the current build, with only measured numbers. |
| [05-DEMO-RUNBOOK-AND-SCORING-CHECKLIST.md](docs/05-DEMO-RUNBOOK-AND-SCORING-CHECKLIST.md) | Beat-by-beat 3–5 minute live hackathon demo script, 3-tier fallback modes (live mic / WAV injector / offline mock), and final judging verification checklist. |

---

## Reviewer Feedback Traceability Matrix

| Reviewer Feedback (`Feedback.jpeg`) | Architectural Defense | Validation Gate |
| :--- | :--- | :--- |
| *"Validate sub-second Hinglish performance in noisy server rooms"* | Bidirectional WebSocket PCM16 streaming (`16 kHz` in / `24 kHz` out), WebRTC noise suppression + speech-band filtering, client audio-buffer flush on barge-in, Gemini Live native audio. | `FB-01` targets include 25+ Hinglish/barge-in utterances across 15/10/5 dB SNR datacenter noise, `p50 TTFA ≤ 700 ms`, `p95 TTFA ≤ 950 ms`, `barge-in stop ≤ 150 ms`, and `Entity F1 ≥ 0.92` at 10 dB SNR. The M2 Gemini Live rehearsal measured a median **1.7 s** to first audio, above the p50 target. |
| *"Test PR-drift detection at scale"* | Async PR webhook queue + idempotent commit-SHA deduplication + a diff-vs-doc classifier comparing `openbao/openbao` Go plugin code against `.mdx` docs. It uses deterministic local rules by default (`TEXT_LLM_PROVIDER=local`) and can opt in to Gemini via `TEXT_LLM_PROVIDER=vertex` (`GEMINI_FAST_MODEL`). | `FB-02` targets: `F1 ≥ 0.91`, `FPR ≤ 0.08`, `≤ ₹5/PR`. **Measured 12 Dec 2026, offline rules, no Gemini:** on 42 real merged `openbao/openbao` PRs (11 with drift) F1 **0.35** (precision 0.50, recall 0.27, false-positive rate 0.10), below target. A 100-PR synthetic run with 70 concurrent webhooks deduplicated to 15 alerts at about ₹2.19/PR (estimate); its F1 of 1.0 is a pipeline check, not accuracy, because the rules and the synthetic mutator share an author. The Gemini run on the 42 real PRs is not done yet. Evidence: [`docs/evidence/fb02/`](docs/evidence/fb02/). |
| *"Keep strict ACLs"* | Two-layer defense-in-depth: **Pre-LLM Data Projection** strips `file:line`, diffs, and internal Jira notes before tool output reaches the model; **Post-LLM DLP Scanner** blocks leaked paths/code from text & TTS. | `FB-03`: 6-role × endpoint/WS/brief matrix + 15+ adversarial Hinglish/English prompt-injection & IDOR red-team tests; **0% raw code leakage** across non-dev roles. |
| *"Spoken confirmation before client briefs"* | Server-side **Two-Phase Action Confirmation Gate** (`pending_actions` with `payload_hash` + 90s TTL). Mutating tools (`stage_pack`, `send_compat_brief`, `create_rfe_ticket`) reject direct calls with `403 CONFIRMATION_REQUIRED`. | `FB-04`: 12+ edge-case tests covering direct call block, `"Haan"` execution, `"Nahi"` abort, ambiguous Hinglish rejection, payload tampering, token replay, expiry, and barge-in invalidation. |

---

## Verified Local Workstation Baseline (Windows)

These tools were checked on the development machine.
- **Git:** `2.37.2.windows.2` (initialized with `main` branch)
- **Node.js / Package Managers:** Node `v24.19.0`, `npm 11.17.0`, `pnpm` available
- **Python / `uv`:** `uv 0.11.26` installed (CPython `3.14.6` currently cached; **Sprint 0 will run `uv python install 3.12`** for full wheel compatibility with `google-adk`, `asyncpg`, and audio/ML packages)
- **Docker / `gcloud`:** Not required during Phase 1 (Mock Mode uses zero-Docker SQLite + local FastAPI + Next.js). `gcloud` CLI is installed only in Phase 3, and **Cloud Build** (`gcloud builds submit`) handles container builds remotely without needing local Docker Desktop.

---

## Original Reference Assets Preserved in Repo Root

- `1795956530957-SutraIdeaSubmissionBWG.pdf` — Official Build with Google Gemini hackathon idea submission deck (12 slides).
- `feedback.jpeg` — Official reviewer feedback screenshot from the organizing/evaluating team.
