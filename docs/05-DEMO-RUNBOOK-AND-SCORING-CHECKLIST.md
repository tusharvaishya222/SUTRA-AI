# 05 — Hackathon Demo Runbook & Pre-Submission Scoring Checklist

This runbook aligns the live 3–5 minute hackathon presentation directly with Slide 11 (*"WHAT OUR DEMO SHOWS"*) and the four reviewer feedback priorities (`Feedback.jpeg`).

> [!IMPORTANT]
> **Gemini Enterprise, status quo (12 Dec 2026): not registered.** There is no Gemini Enterprise app on the project, so there is no Gemini Enterprise chat UI or SSO to show. What is live is the same ADK agent on **Vertex AI Agent Engine**. Do not show, say or imply a Gemini Enterprise integration in the demo or the submission until an app is actually registered.
>
> **Numbers in this runbook:** say only measured numbers. Targets are marked as targets. Measured so far: median **1.7 s** to first audio (M2 rehearsal), barge-in flush **~80 ms**, 7/7 Live cases (6 Dec), and the offline drift numbers in Beat 5.

> [!NOTE]
> **Demo video (1–2 minutes):** follow the scene-by-scene script in [08-DEMO-VIDEO-SCRIPT.md](08-DEMO-VIDEO-SCRIPT.md). It matches the current build on `main` and records locally with real Gemini Live (`scripts/start-rehearsal.ps1`); it also says what the automated hosted runner (`scripts/record-demo.ps1`) covers. The real-mic rehearsal it builds on (M2, 5 Dec 2026) and its measured numbers are in [06-GEMINI-LIVE-STATUS-M1-M2.md](06-GEMINI-LIVE-STATUS-M1-M2.md). The warm-up steps below are for the hosted link (M3, Cloud Run service `sutra-live`, deployed 6 Dec 2026).

---

## 1. Pre-Demo Warmup (15 Minutes Before Judging)

1. The hosted link uses no Cloud SQL (out of scope for the submission), so there is no database to start.
2. Temporarily keep one instance warm so the demo doesn't wait on a cold start: `gcloud run services update sutra-live --region=us-central1 --min-instances=1`. Set it back to `0` right after judging to save credits. (`db-start-stop.ps1` targets the older `sutra-backend` service and doesn't apply to `sutra-live`.)
3. Verify `/voice` (`FinBank (PAM 5.4)`, `support_engineer` role) and `/console` (`Capabilities`, `Drift`, `Review queue`, `Metrics`) are open in side-by-side browser tabs.
4. Confirm `mock-services` state is freshly seeded (`FinBank` on `pg-connector v3.8`, Oracle 19c drift alert ready or triggered live). Use wired headphones in a quiet spot; the simulated noise profile in the diagnostics drawer only affects the offline mock engine, not Gemini Live.

---

## 2. Beat-by-Beat 4-Minute Live Demo Script

### Beat 1 (0:00 – 0:50): Hinglish Voice Question + Mid-Sentence Barge-In
- **Action:** With wired headphones, speak in `/voice` (or type the line as Mode B and say it was typed):
  1. *"PG 16 rotation chalega?"*
  2. As Sutra starts answering MD5/TLS, interrupt mid-sentence: **"Ruko—auth scram-sha-256 hai!"**
- **Noise:** don't claim noisy-room performance. No noisy-room recordings exist yet, and the simulated noise profile only affects the offline mock engine.
- **Point Out to Judges:**
  - Instant audio stop (measured barge-in flush **~80 ms**).
  - The **Answered in** badge shows this turn's measured time to first audio, with tool time in brackets (the M2 rehearsal median was **1.7 s**, so do not call it sub-second). Each Live turn also logs a breakdown: silence window, first transcript, each tool call, first audio.
  - Hinglish synthesis fusing 3 sources: *"Pack v3.9 se supported hai, par FinBank v3.8 pe hai—abhi rotation fail hoga."*

### Beat 2 (0:50 – 1:35): Strict Role-Safe ACLs (Zero Raw Code Leak)
- **Action:** Point to the Proof pill under the reply: `pg-connector v3.9 · Jira PAM-4821 (mock)`.
- **Contrast Demo:** Switch to `/console` as `support_engineer` (manifest proof only; `Drift` tab locked) vs toggling the Role Switcher to `core_dev`, revealing real `openbao/openbao` provenance (`internal/builtin/database/postgresql/scram/scram.go:<line>` and `internal/builtin/database/postgresql/postgresql.go:<line>`).
- **Honest answer:** ask about a product with no evidence (e.g. *"CockroachDB 23 pe password rotation chalega?"*). Sutra says it could not verify support and offers an RFE to the code owner. If a stand-in ticket matches the exact ask (e.g. PostgreSQL 16 reconcile with TLS verify-full, ticket `PAM-4890`), it names that ticket as **mock data** and still says support is unverified.
- **Callout:** Explicitly note the two-layer enforcement (pre-LLM projection + post-LLM DLP scanner) from `FB-03`.

### Beat 3 (1:35 – 2:20): Spoken Read-Back Confirmation Gate & Shareable Brief
- **Action:** Sutra reads back the proposed action: *"Stage pg-connector v3.9 on FinBank-Staging aur verified compatibility brief email karun?"*
- Speak **"Haan"** (show both `"Nahi"` safety and `"Haan"` execution).
- **Point Out to Judges:**
  - Server-side `pending_actions` token + `payload_hash` check (direct LLM calls without `"Haan"` are rejected `403 CONFIRMATION_REQUIRED`).
  - Open the generated shareable brief link (`/briefs/{id}`) showing the client-ready verified compatibility matrix with zero raw code.

### Beat 4 (2:20 – 3:15): Governance Console — Drift Guard, Review Queue & Live HUD
- **Action:** In `/console`, replay a real merged `openbao/openbao` PR from **Real PR replay** (or send the simulated GitHub webhook carrying an OpenBao Go plugin vs `website/content/docs/secrets/databases/*.mdx` mismatch).
- Show the **Drift Alert** appearing in `/console` (`Fix doc` · `Ignore`).
- **Review queue:** as `core_dev`, sync a small public repo that has code or Markdown files (for example `https://github.com/octocat/Spoon-Knife`; a repo with no `.py`, `.ts`, `.tsx`, `.go` or `.md` files queues nothing) in **GitHub repo sync**; one **Repo code sync** item appears in the queue. Afterwards voice answers scan that repo until you sync `openbao/openbao` again or restart. Switch to `security_lead` and approve it: code from someone else's repo counts as evidence only after a security lead approves it, and a rejected sync stays out. (Local run only: the hosted demo only syncs `openbao/openbao`. On the hosted link, approve a pending spoken field note instead.)
- Highlight the **Metrics HUD**: live query count, `% resolved on-site`, `p50/p95 first audio`, and the **estimated** cost per question. Languages supported today: Hinglish, Hindi and English. The `₹420` L3 escalation and `~28× ROI` figures are estimates, not measurements; say so if you use them.

### Beat 5 (3:15 – 4:00): Vertex AI Agent Engine & Reviewer Benchmark Evidence
- **Gemini Enterprise, status quo (12 Dec 2026): not registered.** No Gemini Enterprise app exists on the project, so this beat does not use a Gemini Enterprise tab, chat UI or SSO.
- **Action:** run the same question through `infra/scripts/agent-engine-smoke.py` on **Vertex AI Agent Engine**: the core developer gets `file:line` provenance, the support engineer gets the same verdict without it, and an unknown user is refused.
- **Integration Transparency Note:** Highlight to judges that `openbao/openbao` repo sync, Google Cloud (Gemini Live, Cloud Run) and Vertex AI Agent Engine are live integrations, Gemini Enterprise is not registered, and Jira, Slack, Staging Portal, CRM and Brief Mailer run as inspectable `mock-services` for repeatable, side-effect-safe demo execution.
- Show the measured benchmark numbers, not the targets:
  - **Latency (FB-01 target p50 ≤ 700 ms, not met):** median 1.7 s to first audio in the M2 rehearsal. No noisy-room recordings exist yet, so no noisy-room number is claimed.
  - **Drift on real PRs (FB-02, offline rules, 12 Dec 2026):** 42 merged `openbao/openbao` PRs, 11 with drift: F1 **0.35** (precision 0.50, recall 0.27, false-positive rate 0.10). Evidence: `docs/evidence/fb02/2026-12-12-real-prs-rules-baseline.json`. The Gemini run on the same 42 PRs is not done yet.
  - **Drift pipeline at scale (synthetic, 12 Dec 2026):** 100 synthetic PRs and 70 concurrent webhooks, deduplicated to 15 alerts, about ₹2.19 per PR (estimate). F1 there is 1.0 only because the rules and the synthetic mutator share an author, so present it as a pipeline test, not accuracy. Evidence: `docs/evidence/fb02/2026-12-12-synthetic-pipeline-test.json`.

---

## 3. Three-Tier Demo Resilience & Fallback Modes

| Mode | When to Use | How It Works |
| :--- | :--- | :--- |
| **Mode A: Live Mic + Live Gemini Live** | Quiet/normal audio + strong venue Wi-Fi | Live headset mic → browser AudioWorklet → Cloud Run WebSocket → Gemini Live API (`SUTRA_ENV=gcp`). |
| **Mode B: Typed fallback** | Loud hall echo or mic hardware glitch | Type the question in `/voice`; it goes over the same WebSocket to Gemini Live and the answer is spoken. Say on screen that the line was typed. (A pre-recorded WAV injector was planned, but the repo has no recordings yet: `fixtures/audio/live/` holds only the manifest and recording script.) |
| **Mode C: Offline Local Mock Mode** | Venue Wi-Fi outage | Run local stack with `SUTRA_ENV=mock` on laptop (`localhost:3000`). Full WebSocket audio, barge-in, 8 tools, ACLs, confirmation gate, and Console work identically with zero internet. |

---

## 4. Final Pre-Submission Verification Checklist

### Deck Promises (`1795956530957-SutraIdeaSubmissionBWG.pdf`)
- [ ] **Code-to-Capability Extractor:** Extracts `feature × version × config` from real `openbao/openbao` (`plugins/database/*`, `builtin/logical/ssh/*`, `CODEOWNERS`) + synthesized Jira/Slack feeds.
- [ ] **CI Doc–Code Drift Guard:** PR webhook detects OpenBao Go plugin vs `website/content/docs/secrets/**/*.mdx` mismatch.
- [ ] **Vernacular Real-Time Voice:** Hinglish/Hindi/English streaming + mid-sentence barge-in (`"Ruko—auth scram-sha-256 hai!"`).
- [ ] **Multi-Source, Role-Safe Grounding:** Support sees `pg-connector v3.9 · Jira PAM-4821 (mock)`; Devs see `internal/builtin/database/postgresql/scram/scram.go:<line>`.
- [ ] **On-the-Spot Actions & Read-Back:** Stages pack + emails verified brief + routes `CODEOWNERS` RFE via `mock-services` only after `"Haan"`.
- [ ] **2-Way Learn Loop:** Spoken field note → Lead review queue → KB update.
- [ ] **Live HUD & Unit Economics:** Tracks TTFA, resolution rate and estimated `₹/query`.
- [x] **GCP Integration:** ADK agent deployed on Vertex AI Agent Engine (6 Dec 2026).
- [ ] **Gemini Enterprise:** status quo (12 Dec 2026) **not registered**. Registering needs a Gemini Enterprise licence or trial, the `discoveryengine.admin` role and an identity provider ([04](04-GCP-AND-GEMINI-ENTERPRISE-INTEGRATION.md) §7). Until then, the submission says "Agent Engine deployed; Gemini Enterprise not registered".

### Reviewer Feedback Gates (`Feedback.jpeg`)
- [ ] **`FB-01` target (not met):** Sub-second Hinglish (`p50 ≤ 700 ms`, `p95 ≤ 950 ms`) & `Entity F1 ≥ 0.92` at 10 dB server-room noise. Measured: median 1.7 s (M2, quiet room). Noisy-room clips not recorded yet.
- [ ] **`FB-02` target (not met on real PRs):** `F1 ≥ 0.91`, `FPR ≤ 0.08`, `≤ ₹5/PR`. Measured offline on 42 real PRs: F1 0.35, FPR 0.10. Synthetic pipeline test: 70 concurrent webhooks, ~₹2.19/PR (estimate). Gemini run not done.
- [ ] **`FB-03` Passed:** Strict ACLs (`0%` raw code leaks across 6 roles & 15+ red-team prompts).
- [ ] **`FB-04` Passed:** Spoken confirmation gate (`12/12` edge-case tests passing; zero unconfirmed briefs/mutations).
