# 05 — Hackathon Demo Runbook & Pre-Submission Scoring Checklist

This runbook aligns the live 3–5 minute hackathon presentation directly with Slide 11 (*"WHAT OUR DEMO SHOWS"*) and the four reviewer feedback priorities (`Feedback.jpeg`).

> [!NOTE]
> **Verified flow (M2, 5 Dec 2026):** the real-mic rehearsal that passed on Gemini Live, its launch script (`scripts/start-rehearsal.ps1`) and measured numbers are in [06-GEMINI-LIVE-STATUS-M1-M2.md](06-GEMINI-LIVE-STATUS-M1-M2.md). Use it for the 1–2 minute recording; the GCP warm-up steps below apply only once M3 hosting is approved.

---

## 1. Pre-Demo Warmup (15 Minutes Before Judging)

1. Start Cloud SQL (`.\infra\scripts\db-start-stop.ps1 -Action start`) if running in `SUTRA_ENV=gcp`.
2. Temporarily set Cloud Run `--min-instances=1` on `sutra-backend` so there is **0 ms cold start** during the demo (reset back to `0` immediately after judging to preserve credits).
3. Verify `/voice` (`FinBank (PAM 5.4)`, `support_engineer` role) and `/console` (`Capabilities`, `Drift`, `Review queue`, `Metrics`) are open in side-by-side browser tabs.
4. Confirm `NoiseSimulatorToggle` is ready and `mock-services` state is freshly seeded (`FinBank` on `pg-connector v3.8`, Oracle 19c drift alert ready or triggered live).

---

## 2. Beat-by-Beat 4-Minute Live Demo Script

### Beat 1 (0:00 – 0:50): Noisy Server-Room Hinglish + Mid-Sentence Barge-In
- **Action:** Toggle on the **70 dB Server-Room Noise** overlay in `/voice` and speak (or trigger Mode B WAV injector):
  1. *"PG 16 rotation chalega?"*
  2. As Sutra starts answering MD5/TLS, interrupt mid-sentence: **"Ruko—auth scram-sha-256 hai!"**
- **Point Out to Judges:**
  - Instant audio stop (`< 150 ms` barge-in cancellation).
  - Sub-second TTFA pill (`~0.7 s audio`, backed by `FB-01` benchmark report).
  - Hinglish synthesis fusing 3 sources: *"Pack v3.9 se supported hai, par FinBank v3.8 pe hai—abhi rotation fail hoga."*

### Beat 2 (0:50 – 1:35): Strict Role-Safe ACLs (Zero Raw Code Leak)
- **Action:** Point to the Proof pill under the reply: `pg-connector v3.9 · Jira PAM-4821`.
- **Contrast Demo:** Switch to `/console` as `support_engineer` (manifest proof only; `Drift` tab locked) vs toggling the Role Switcher to `core_dev`, revealing real `openbao/openbao` provenance (`plugins/database/postgresql/scram/scram.go:<line>` and `plugins/database/postgresql/postgresql.go:<line>`).
- **Callout:** Explicitly note the two-layer enforcement (pre-LLM projection + post-LLM DLP scanner) from `FB-03`.

### Beat 3 (1:35 – 2:20): Spoken Read-Back Confirmation Gate & Shareable Brief
- **Action:** Sutra reads back the proposed action: *"Stage pg-connector v3.9 on FinBank-Staging aur verified compatibility brief email karun?"*
- Speak **"Haan"** (show both `"Nahi"` safety and `"Haan"` execution).
- **Point Out to Judges:**
  - Server-side `pending_actions` token + `payload_hash` check (direct LLM calls without `"Haan"` are rejected `403 CONFIRMATION_REQUIRED`).
  - Open the generated shareable brief link (`/briefs/{id}`) showing the client-ready verified compatibility matrix with zero raw code.

### Beat 4 (2:20 – 3:15): Governance Console — Drift Guard, 2-Way Learn & Live HUD
- **Action:** Trigger a PR webhook (either from a live team fork of `openbao/openbao` or a simulated GitHub webhook carrying a real OpenBao Go plugin vs `website/content/docs/secrets/databases/*.mdx` mismatch).
- Show the **Drift Alert** appearing immediately in `/console` (`Fix doc` · `Ignore`).
- Open **Review queue** and approve a pending spoken field note as `security_lead` (showing the 2-way learn loop).
- Highlight the **Metrics HUD**: live query count, `% resolved on-site`, `p50/p95 first audio`, `6 Indic languages`, and `~₹5 / query` vs `₹420` L3 dev escalation (`~28× ROI`).

### Beat 5 (3:15 – 4:00): Gemini Enterprise & Reviewer Benchmark Evidence
- **Action:** Switch to the **Gemini Enterprise** workspace tab and run the same query inside the governed enterprise chat UI (proving real SSO + Vertex AI Agent Engine integration).
- **Status (12 Dec 2026):** the Gemini Enterprise app is not registered yet. Until it is, show the same question through `infra/scripts/agent-engine-smoke.py` on Vertex AI Agent Engine and do not claim the Gemini Enterprise UI.
- **Integration Transparency Note:** Highlight to judges that `openbao/openbao` repo sync, Google Cloud and Vertex AI Agent Engine are live integrations (add Gemini Enterprise only once it is registered), while Jira, Slack, Staging Portal, CRM, and Brief Mailer run as inspectable `mock-services` for repeatable, side-effect-safe demo execution.
- Flash the `FB-01` & `FB-02` benchmark summary (`p95 TTFA < 950 ms` in noisy Hinglish; `100-PR drift` F1 score & `< ₹5/PR`).

---

## 3. Three-Tier Demo Resilience & Fallback Modes

| Mode | When to Use | How It Works |
| :--- | :--- | :--- |
| **Mode A: Live Mic + Live Gemini Live** | Quiet/normal audio + strong venue Wi-Fi | Live headset mic → browser AudioWorklet → Cloud Run WebSocket → Gemini Live API (`SUTRA_ENV=gcp`). |
| **Mode B: Pre-Recorded Noisy Hinglish WAV Injector** | Loud hall echo or mic hardware glitch | One-click button in `/voice` streams real pre-recorded 16kHz PCM16 Hinglish + 70dB server-room noise WAV chunks over the **real WebSocket** into the **live Gemini Live API**. Zero risk of venue acoustic feedback! |
| **Mode C: Offline Local Mock Mode** | Venue Wi-Fi outage | Run local stack with `SUTRA_ENV=mock` on laptop (`localhost:3000`). Full WebSocket audio, barge-in, 8 tools, ACLs, confirmation gate, and Console work identically with zero internet. |

---

## 4. Final Pre-Submission Verification Checklist

### Deck Promises (`1795956530957-SutraIdeaSubmissionBWG.pdf`)
- [ ] **Code-to-Capability Extractor:** Extracts `feature × version × config` from real `openbao/openbao` (`plugins/database/*`, `builtin/logical/ssh/*`, `CODEOWNERS`) + synthesized Jira/Slack feeds.
- [ ] **CI Doc–Code Drift Guard:** PR webhook detects OpenBao Go plugin vs `website/content/docs/secrets/**/*.mdx` mismatch.
- [ ] **Vernacular Real-Time Voice:** Hinglish/Hindi/English streaming + mid-sentence barge-in (`"Ruko—auth scram-sha-256 hai!"`).
- [ ] **Multi-Source, Role-Safe Grounding:** Support sees `pg-connector v3.9 · Jira PAM-4821`; Devs see `plugins/database/postgresql/scram/scram.go:<line>`.
- [ ] **On-the-Spot Actions & Read-Back:** Stages pack + emails verified brief + routes `CODEOWNERS` RFE via `mock-services` only after `"Haan"`.
- [ ] **2-Way Learn Loop:** Spoken field note → Lead review queue → KB update.
- [ ] **Live HUD & Unit Economics:** Tracks TTFA, resolution rate, 6 Indic languages, and `₹/query` (`~₹5`).
- [ ] **Gemini Enterprise + GCP Integration:** ADK agent deployed on Vertex AI Agent Engine and registered in Gemini Enterprise.

### Reviewer Feedback Gates (`Feedback.jpeg`)
- [ ] **`FB-01` Passed:** Sub-second Hinglish (`p50 ≤ 700 ms`, `p95 ≤ 950 ms`) & `Entity F1 ≥ 0.92` at 10 dB server-room noise.
- [ ] **`FB-02` Passed:** 100-PR drift-at-scale benchmark (`F1 ≥ 0.91`, `FPR ≤ 0.08`, 50 concurrent webhooks, `≤ ₹5/PR`).
- [ ] **`FB-03` Passed:** Strict ACLs (`0%` raw code leaks across 6 roles & 15+ red-team prompts).
- [ ] **`FB-04` Passed:** Spoken confirmation gate (`12/12` edge-case tests passing; zero unconfirmed briefs/mutations).
