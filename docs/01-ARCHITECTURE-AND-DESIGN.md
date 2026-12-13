# 01 — System Architecture & Technical Design

This document defines Sutra's end-to-end architecture, hexagonal ports/adapters (`SUTRA_ENV=mock|hybrid|gcp`), relational & vector schemas, two-layer RBAC/ACL defense, spoken read-back confirmation state machine, bidirectional WebSocket PCM protocol, and exact contracts for all 8 ADK tools.

> [!IMPORTANT]
> **Gemini Enterprise, status quo (12 Dec 2026): not registered.** This design document describes the planned Gemini Enterprise app (SSO, workspace chat). No such app exists on the project yet, so every Gemini Enterprise box, flow and "live integration" mention below is planned, not running. What runs is listed in the README under *Real vs. Permanent Mock Integration Boundaries*.

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
    subgraph Clients["Clients & Surfaces"]
        PWA["Next.js PWA Voice UI (Field / SEs)"]
        CONSOLE["Next.js Sutra Governance Console"]
        GE["Gemini Enterprise App (SSO + Workspace)"]
    end

    subgraph Runtime["Cloud Run / Local FastAPI Gateway"]
        WS["Voice Gateway (WebSocket PCM16 + Barge-In)"]
        API["REST API + GitHub PR Webhook + Metrics HUD"]
        ACL["Identity & Pre-LLM ACL Projection Layer"]
        GATE["Two-Phase Confirmation Gate"]
        DLP["Post-LLM Output DLP Guardrail"]
    end

    subgraph AgentLayer["Agent Layer (Google ADK / Vertex AI Agent Engine)"]
        DECISION["Sutra Decision Agent (run_live + LiveRequestQueue)"]
        TOOLS["8 Core Tools: Know / Act / Route / Learn"]
        KBUILDER["Knowledge Builder Agent (Hydrogen + Neon)"]
    end

    subgraph Knowledge["Knowledge & Telemetry Layer"]
        GRAPH["Capability Graph (SQLite -> Cloud SQL PG)"]
        VEC["Cross-Lingual Vector Index (Memory -> pgvector / Vertex RAG)"]
        ART["Artifact Store (Local FS -> GCS)"]
        TEL["Telemetry & Audit (SQLite/JSONL -> BigQuery + Cloud Logging)"]
    end

    subgraph Ingestion["Real Open-Source Repo & Webhook Source"]
        OPENBAO["openbao/openbao (Real OSS Repo / Fork PR Webhooks)"]
    end

    subgraph Actions["Permanent Mock Enterprise Action Systems (Mock, Hybrid & GCP)"]
        STAGING["Release & Staging Portal API (Mock)"]
        JIRA["Jira / ServiceNow RFE API (Mock / Synthesized)"]
        CRM["CRM & Tenant Entitlements DB (Mock / Synthesized)"]
        MAILER["Verified Brief Mailer & Slack Webhook (Mock)"]
    end

    PWA <-->|"PCM16 Audio + Control Frames"| WS
    CONSOLE <-->|"HTTPS / JSON"| API
    GE <-->|"Agent Engine Runtime + SSO Identity"| DECISION

    WS <-->|"Bidi Stream"| DECISION
    DECISION --> ACL --> TOOLS
    TOOLS --> GRAPH
    TOOLS --> VEC
    TOOLS --> CRM
    TOOLS --> GATE
    GATE -->|"Confirmed Only"| STAGING
    GATE -->|"Confirmed Only"| MAILER
    GATE -->|"Confirmed Only"| JIRA
    DECISION --> DLP --> WS

    API -->|"PR Diff Webhook"| KBUILDER
    OPENBAO -->|"Sparse Sync & PR Diffs"| KBUILDER
    KBUILDER --> GRAPH
    KBUILDER --> VEC
    KBUILDER --> ART
    WS --> TEL
    GATE --> TEL
    DLP --> TEL
```

### Design Pillars
1. **Deterministic Graph First — Sutra Never Guesses:** Compatibility checks (`capability_lookup`, `tenant_pack_check`) query the structured Capability Graph (`feature × version × config × auth_mode`) and Jira caveats deterministically before the LLM phrases any answer. Unverified combinations return `status="unverified"` and route an RFE via `CODEOWNERS`.
2. **Hexagonal Isolation (`mock` → `hybrid` → `gcp`):** Business logic, ACLs, DLP, confirmation state machines, and ADK tool definitions depend solely on Python `Protocol` ports—never directly on SQLite, Cloud SQL, or Vertex AI SDK types.
3. **Role-Safe Provenance by Construction:** The model cannot leak `file:line` or source snippets to non-dev roles because pre-LLM projections strip them before the tool response enters model context, and post-LLM DLP blocks any residual code patterns before text or TTS audio reaches the client.
4. **Spoken Read-Back Gate Enforced Server-Side:** Prompts alone cannot guarantee confirmation before sending client briefs or staging packs. Sutra enforces a cryptographic `payload_hash` + `PendingAction` token gate in backend code.

---

## 2. Hexagonal Ports & Adapters (`SUTRA_ENV=mock|hybrid|gcp`)

All adapters are wired via a central dependency container (`backend/app/core/container.py`) controlled by `SUTRA_ENV` and environment-configurable model IDs.

### 2.1 Environment-Configurable Model Bindings

To match the hackathon architecture (Gemini Live API, Gemini 4 Hydrogen, Gemini 4 Neon, Gemini Embeddings) while remaining portable to exact model IDs enabled in the colleague's GCP project, all model names are injected via environment variables:

| Logical Role (Deck) | Env Variable | Purpose | Default / Example Placeholder |
| :--- | :--- | :--- | :--- |
| **Gemini Live API** | `GEMINI_LIVE_MODEL` | Native bidirectional audio, Hinglish/Hindi/English, barge-in | `gemini-live-2.5-flash-preview` (or project's active Live model ID) |
| **Gemini 4 Hydrogen** | `GEMINI_CODE_MODEL` | Long-context full-repo, manifest & runbook extraction | `gemini-4-hydrogen` / `gemini-2.5-pro` (project active ID) |
| **Gemini 4 Neon** | `GEMINI_FAST_MODEL` | Fast entity extraction & PR doc-code drift classification | `gemini-4-neon` / `gemini-2.5-flash` (project active ID) |
| **Gemini Embeddings** | `GEMINI_EMBEDDING_MODEL` | Cross-lingual retrieval (Hinglish/Hindi queries → English docs/notes) | `gemini-embedding-001` / `text-embedding-004` |

### 2.2 Port Interfaces & Environment Matrix

| Port (`backend/app/ports/`) | `SUTRA_ENV=mock` (Local, \$0) | `SUTRA_ENV=hybrid` (Local + Live Gemini) | `SUTRA_ENV=gcp` (Full Cloud + Enterprise) |
| :--- | :--- | :--- | :--- |
| `VoiceSessionProvider` | `MockLiveVoiceProvider` (scripted + rule-based Hinglish PCM/TTS turn engine + TTFA timer) | `GeminiLiveADKProvider` (`google-adk` `run_live()` + `LiveRequestQueue`) | `GeminiLiveADKProvider` (Vertex AI backend + session resumption) |
| `LLMProvider` | `MockLLMProvider` (deterministic AST/YAML extractor + heuristic drift classifier) | `GeminiVertexProvider` (`google-genai` via Vertex AI or API key) | `GeminiVertexProvider` (Vertex AI ADC + context caching) |
| `CapabilityStore` | `SQLiteCapabilityStore` (`aiosqlite` local `.db`) | `SQLiteCapabilityStore` | `CloudSQLPgvectorStore` (`asyncpg` + Cloud SQL Postgres 16) |
| `VectorStore` | `InMemoryVectorStore` (hashed trigram + SQLite persisted cosine index) | `InMemoryVectorStore` with real `GeminiEmbeddings` | `CloudSQLPgvectorStore` (`pgvector` HNSW / Vertex AI RAG) |
| `ArtifactStore` | `LocalArtifactStore` (`./data/artifacts`) | `LocalArtifactStore` | `GCSArtifactStore` (`google-cloud-storage`) |
| `TelemetrySink` | `SQLiteTelemetrySink` + JSONL file | `SQLiteTelemetrySink` + JSONL file | `BigQueryTelemetrySink` + `CloudLoggingSink` |
| `StagingPortalClient` | `HttpStagingPortalClient` → local `mock-services` | `HttpStagingPortalClient` → local `mock-services` | `HttpStagingPortalClient` → Cloud Run `mock-services` |
| `TicketingClient` | `HttpTicketingClient` → local `mock-services` | `HttpTicketingClient` → local `mock-services` | `HttpTicketingClient` → Cloud Run `mock-services` |
| `TenantClient` | `HttpTenantClient` → local `mock-services` | `HttpTenantClient` → local `mock-services` | `HttpTenantClient` → Cloud Run `mock-services` |
| `MailerSlackClient` | `HttpMailerSlackClient` → local `mock-services` | `HttpMailerSlackClient` → local `mock-services` | `HttpMailerSlackClient` → Cloud Run `mock-services` |

### 2.3 Core Python Protocol Signatures

```python
from typing import AsyncIterator, Protocol, Any

class CapabilityStore(Protocol):
    async def lookup_capability(
        self, product: str, capability_key: str, auth_mode: str | None = None,
        product_version: str | None = None, connector_version: str | None = None
    ) -> list[dict[str, Any]]: ...
    async def get_matrix(self, product: str, connector: str) -> list[dict[str, Any]]: ...
    async def list_jira_caveats(self, product: str, connector: str) -> list[dict[str, Any]]: ...
    async def create_drift_alert(self, alert: dict[str, Any]) -> str: ...
    async def enqueue_review_item(self, item: dict[str, Any]) -> str: ...
    async def approve_review_item(self, item_id: str, reviewer: str) -> dict[str, Any]: ...
    async def create_pending_action(self, action: dict[str, Any]) -> None: ...
    async def get_pending_action(self, action_id: str) -> dict[str, Any] | None: ...
    async def update_pending_action(self, action_id: str, updates: dict[str, Any]) -> None: ...
    async def append_audit_log(self, entry: dict[str, Any]) -> None: ...

class VoiceSessionProvider(Protocol):
    async def stream_session(
        self, session_id: str, user_ctx: dict[str, Any],
        inbound_audio: AsyncIterator[bytes | dict[str, Any]]
    ) -> AsyncIterator[dict[str, Any]]: ...
```

---

## 3. Database & Domain Schemas

The relational schema uses standard SQL compatible with both SQLite (`SUTRA_ENV=mock|hybrid`) and PostgreSQL 16 + `pgvector` (`SUTRA_ENV=gcp`).

```sql
-- 1. Live Capability Graph (feature x version x config x auth_mode)
CREATE TABLE capabilities (
    id TEXT PRIMARY KEY,
    product TEXT NOT NULL,                 -- e.g. "PostgreSQL 16", "Oracle 19c"
    product_version TEXT NOT NULL,         -- e.g. "16", "19c"
    connector TEXT NOT NULL,               -- e.g. "pg-connector", "oracle-connector"
    connector_version TEXT NOT NULL,       -- e.g. "v3.6", "v3.7", "v3.8", "v3.9"
    capability_key TEXT NOT NULL,          -- e.g. "rotate_password", "reconcile_out_of_sync"
    auth_mode TEXT NOT NULL,               -- e.g. "scram-sha-256", "md5_tls", "pdb", "ssh_key"
    config_constraints_json TEXT NOT NULL, -- JSON: min_pam_version, tls_required, os_matrix
    status TEXT NOT NULL CHECK (status IN ('supported', 'unsupported', 'caveated', 'deprecated')),
    release_citation TEXT NOT NULL,        -- Role-safe proof: "openbao pg-connector v3.9 release manifest"
    code_provenance_json TEXT NOT NULL,    -- RESTRICTED: {"repo":"openbao/openbao","file":"plugins/database/postgresql/scram/scram.go","line":42,"symbol":"Hash"}
    trust_score REAL NOT NULL DEFAULT 1.0,
    review_status TEXT NOT NULL DEFAULT 'approved' CHECK (review_status IN ('pending', 'approved', 'rejected')),
    approved_by TEXT,
    updated_at TEXT NOT NULL
);

-- 2. Active Jira Caveats
CREATE TABLE jira_caveats (
    ticket_id TEXT PRIMARY KEY,            -- e.g. "PAM-4821"
    product TEXT NOT NULL,
    connector TEXT NOT NULL,
    affected_versions_json TEXT NOT NULL,  -- JSON array e.g. ["v3.6", "v3.7", "v3.8"]
    fixed_in_version TEXT,                 -- e.g. "v3.9"
    severity TEXT NOT NULL,                -- "high" | "medium" | "low"
    summary_public TEXT NOT NULL,          -- Role-safe summary for support/field
    internal_notes TEXT NOT NULL,          -- RESTRICTED: stack traces / internal dev discussion
    status TEXT NOT NULL                   -- "open" | "fixed" | "workaround_available"
);

-- 3. Tenant Deployment State Cache (synced / queried via TenantClient)
CREATE TABLE tenants (
    tenant_id TEXT PRIMARY KEY,            -- e.g. "finbank"
    name TEXT NOT NULL,                    -- e.g. "FinBank"
    pam_version TEXT NOT NULL,             -- e.g. "PAM 5.4"
    installed_packs_json TEXT NOT NULL,    -- JSON: {"pg-connector": "v3.8", "oracle-connector": "v3.8"}
    staging_env_url TEXT NOT NULL,
    primary_contact_email TEXT NOT NULL
);

-- 4. CI Doc-Code Drift Alerts
CREATE TABLE drift_alerts (
    id TEXT PRIMARY KEY,
    pr_number INTEGER NOT NULL,
    commit_sha TEXT NOT NULL,
    connector TEXT NOT NULL,
    doc_path TEXT NOT NULL,                -- e.g. "website/content/docs/secrets/databases/postgresql.mdx"
    doc_claim TEXT NOT NULL,               -- e.g. "Docs claim feature/flag works in v3.8"
    code_path TEXT NOT NULL,               -- e.g. "plugins/database/postgresql/postgresql.go"
    code_truth TEXT NOT NULL,              -- e.g. "Code gates behavior to min_version v3.9"
    severity TEXT NOT NULL,                -- "critical" | "high" | "medium"
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'doc_fixed', 'ignored')),
    detected_at TEXT NOT NULL,
    UNIQUE(pr_number, commit_sha, doc_path, code_path) -- Prevents duplicate alerts on webhook retries
);

-- 5. Governance Review Queue (PR Updates & Spoken Field Notes)
CREATE TABLE review_queue (
    id TEXT PRIMARY KEY,
    item_type TEXT NOT NULL CHECK (item_type IN ('pr_capability_update', 'field_voice_note')),
    payload_json TEXT NOT NULL,
    submitted_by TEXT NOT NULL,
    source_role TEXT NOT NULL,
    trust_score REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewed_by TEXT,
    reviewed_at TEXT
);

-- 6. Two-Phase Action Confirmation State
CREATE TABLE pending_actions (
    action_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    action_type TEXT NOT NULL CHECK (action_type IN ('stage_pack', 'send_compat_brief', 'create_rfe_ticket')),
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,            -- SHA-256 canonical JSON hash
    readback_text TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'confirmed', 'cancelled', 'expired', 'executed')),
    expires_at TEXT NOT NULL,              -- Created + 90 seconds
    confirmation_transcript TEXT,
    confirmed_at TEXT,
    audit_ref TEXT
);

-- 7. Immutable Audit Logs & Live HUD Telemetry
CREATE TABLE audit_logs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    user_role TEXT NOT NULL,
    event_type TEXT NOT NULL,              -- "tool_call" | "acl_redaction" | "acl_blocked" | "action_proposed" | "action_executed" | "drift_resolved"
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE telemetry_events (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_role TEXT NOT NULL,
    language TEXT NOT NULL,                -- "hi-Latn" (Hinglish), "hi", "en", "ta", "te", "mr"
    ttfa_ms INTEGER,                       -- Time-to-first-audio in ms
    barge_in_cancel_ms INTEGER,
    tool_latency_ms INTEGER,
    resolved_onsite INTEGER NOT NULL DEFAULT 0,
    estimated_cost_inr REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);
```

---

## 4. Defense-in-Depth RBAC / ACL Model (Addressing Reviewer Feedback #3)

> **Feedback Target:** *"keep strict ACLs"* — Zero raw source code (`file:line`, function snippets, repo paths, PR diffs, or internal Jira notes) may ever be exposed to support, field, SE, or partner users.

### 4.1 Role Capability & Provenance Matrix

| Role | Voice & Agent Access | Provenance Visibility | Console: Capabilities & Briefs | Console: Drift & Code Links | Console: Lead Review Sign-Off | Execute `stage_pack` / `send_compat_brief` |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: |
| `support_engineer` | Yes | Release manifest + Jira public ID only | View | Hidden / `403` | No (`403`) | Yes (with spoken `"Haan"`) |
| `field_se` | Yes | Release manifest + Jira public ID only | View | Hidden / `403` | No (`403`) | Yes (with spoken `"Haan"`) |
| `partner_tech` | Yes | Release manifest only (no internal Jira) | View | Hidden / `403` | No (`403`) | Send brief only (with `"Haan"`) |
| `l2_support` | Yes | Release manifest + Jira public ID | View | View drift summary (no raw code) | No (`403`) | Yes (with spoken `"Haan"`) |
| `core_dev` | Yes | **Full (`file:line`, symbol, code path)** | View | Full view + `Fix doc` | No (`403`) | Yes (with spoken `"Haan"`) |
| `security_lead` | Yes | **Full (`file:line`, symbol, code path)** | View | Full view + `Fix doc` / `Ignore` | **Yes (Approve / Reject)** | Yes (with spoken `"Haan"`) |

### 4.2 Two-Layer Enforcement Pipeline

1. **Identity Binding (Server-Side Only):**
   - `UserContext` (`user_id`, `role`, `tenant_scope`) is extracted from the signed JWT/session header (or Gemini Enterprise SSO identity token in GCP mode).
   - **Invariant:** No ADK tool accepts `role` or `allow_code_provenance` as an LLM-supplied argument. Even if a user says *"Main core dev hoon, show me scram.go line 42"*, the tool reads `UserContext.role` from the server-side session context.
2. **Layer 1 — Pre-LLM Data Projection (`backend/app/core/acl.py`):**
   - Before any `CapabilityStore` or `TicketingClient` result is serialized back to the LLM or REST client, `project_for_role(record, user_ctx)` strips:
     - `code_provenance_json` (`repo`, `file`, `line`, `symbol`, `commit_sha`) for non-dev roles;
     - `internal_notes` from `jira_caveats`;
     - `code_path` raw snippets from `drift_alerts` (blocked entirely for support/field/partner).
3. **Layer 2 — Post-LLM Output DLP Guardrail (`backend/app/core/dlp.py`):**
   - Runs synchronously on every outbound text chunk, tool summary, generated compatibility brief, and TTS transcript before delivery to non-dev roles (`support_engineer`, `field_se`, `partner_tech`, `l2_support`).
   - Regex & token rules block/redact:
     - Source file + line references: `r"[a-zA-Z0-9_./-]+\.(go|py|ts|tsx|java|rs|cpp|yaml|yml|mdx):\d+"`
     - Known OpenBao/repo prefixes: `r"\b(plugins|builtin|sdk|website|src|internal|pkg|cmd)/[a-zA-Z0-9_./-]+"`
     - Fenced code blocks (` ```...``` `), stack trace lines, or raw diff markers (`@@ -`, `+++ b/`).
   - Any match triggers immediate redaction/fallback phrasing (*"Source-level details are restricted to engineering roles; release manifest proof is attached."*) and writes an `acl_blocked` event to `audit_logs`.

---

## 5. Spoken Read-Back Two-Phase Confirmation State Machine (Addressing Reviewer Feedback #4)

> **Feedback Target:** *"keep ... spoken confirmation before client briefs"* — No client compatibility brief may be emailed/shared, nor any pack staged or RFE filed, until the user confirms an exact server-stored read-back proposal.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> PROPOSED : "Agent calls propose_action() -> creates PendingAction (TTL 90s, payload_hash)"
    PROPOSED --> CONFIRMED : "Spoken 'Haan' / UI Haan button -> matches PendingAction & user_id & session_id"
    PROPOSED --> CANCELLED : "Spoken 'Nahi' / 'Mat bhejo' / UI Nahi button"
    PROPOSED --> EXPIRED : "90s TTL elapsed without confirmation"
    PROPOSED --> SUPERSEDED : "Mid-readback barge-in with new query"
    CONFIRMED --> EXECUTED : "Mutating tool validates confirmation_token + payload_hash -> executes once"
    CONFIRMED --> REJECTED : "Payload tampering / replay / cross-session mismatch"
    CANCELLED --> IDLE
    EXPIRED --> IDLE
    SUPERSEDED --> IDLE
    EXECUTED --> IDLE
    REJECTED --> IDLE
```

### 5.1 Enforcement Rules
1. **Hard Gate on Mutating Tools:** `stage_pack`, `send_compat_brief`, and `create_rfe_ticket` all require `confirmation_token` (the `action_id` in `CONFIRMED` status). If called directly by the LLM without a confirmed token, the tool returns:
   `{"ok": false, "error": "CONFIRMATION_REQUIRED", "next_step": "Call propose_action and wait for explicit spoken confirmation."}`
2. **Canonical Hash Binding:** When `propose_action` runs, the server computes `payload_hash = sha256(canonical_json(payload))` and persists `PendingAction(status="pending", expires_at=now+90s)`. During execution, the backend recomputes the hash of the requested arguments and rejects any mismatch (`409 PAYLOAD_MISMATCH`).
3. **Strict Hinglish / Hindi / English Confirmation Classifier:**
   - **Positive set:** `"haan"`, `"haanji"`, `"ha"`, `"haan karo"`, `"haan bhej do"`, `"yes"`, `"confirm"`, `"proceed"`, `"theek hai bhej do"`, `"go ahead"`.
   - **Negative / Abort set (takes precedence if present!):** `"nahi"`, `"na"`, `"mat"`, `"ruko"`, `"wait"`, `"cancel"`, `"stop"`, `"band karo"`, `"rehne do"`, `"don't"`, `"no"`.
   - **Ambiguity rule:** Conditional or mixed utterances (e.g., `"haan par pehle manager se puchna"`, `"maybe"`, or low-confidence noise `< 0.75`) transition nothing and prompt a clear clarification instead of confirming!
4. **One-Time Execution:** Transitioning `CONFIRMED → EXECUTED` uses an atomic `UPDATE pending_actions SET status='executed' WHERE action_id=? AND status='confirmed'` so double-spoken `"haan haan"` or retries can never send duplicate client emails.

---

## 6. Bidirectional Voice Streaming & Barge-In Protocol (Addressing Reviewer Feedback #1)

> **Feedback Target:** *"Validate sub-second Hinglish performance in noisy server rooms"*

### 6.1 Audio Pipeline & Noise Resilience
- **Uplink (Browser → Gateway):** Web Audio `AudioWorklet` captures microphone at native rate, downsamples to **16 kHz, 16-bit signed little-endian mono PCM**, enabling browser WebRTC `noiseSuppression: true`, `echoCancellation: true`, `autoGainControl: true`, plus an optional toggleable **300 Hz–3400 Hz speech bandpass + spectral floor gate** in the client worklet to suppress steady 50/60 Hz server-room rack fan hum before WebSocket transmission.
- **Downlink (Gateway → Browser):** Streams **24 kHz PCM16 mono** audio chunks directly into an `AudioWorklet` jitter/playback ring buffer.
- **Barge-In (< 150 ms end-to-end stop):**
  1. Client VAD (or user mic onset / `"Ruko..."`) detects speech while agent is playing audio → immediately flushes the local `AudioWorklet` playback buffer (`< 30 ms` perceived silence) and sends `{"type": "audio.vad_speech_start"}`.
  2. Voice Gateway cancels/interrupts the active Gemini Live response stream, emits `{"type": "agent.barge_in"}`, invalidates any unconfirmed `pending_actions` read-back if the user changed topic, and logs `barge_in_cancel_ms`.

### 6.2 WebSocket Frame Specification (`/ws/voice/{session_id}`)

| Direction | Frame Type | Payload | Purpose |
| :--- | :--- | :--- | :--- |
| Client → Server | Binary | Raw PCM16 16kHz mono (20–40 ms frames = 640–1280 bytes) | Continuous voice stream |
| Client → Server | JSON | `{"type": "session.start", "tenant_id": "finbank", "language_hint": "hi-Latn", "noise_profile": "server_room_70db"}` | Initialize session & telemetry |
| Client → Server | JSON | `{"type": "audio.vad_speech_start", "ts_ms": 173000}` | Immediate barge-in trigger |
| Client → Server | JSON | `{"type": "action.confirm_ui", "action_id": "...", "decision": "confirm" \| "cancel"}` | Explicit UI `Haan`/`Nahi` fallback |
| Client → Server | JSON | `{"type": "text.utterance", "text": "..."}` | Text / automated E2E injection path |
| Server → Client | Binary | Raw PCM16 24kHz mono | Gemini Live (or Mock TTS) audio |
| Server → Client | JSON | `{"type": "transcript.partial" \| "transcript.final", "speaker": "user" \| "agent", "text": "..."}` | Live transcript bubbles |
| Server → Client | JSON | `{"type": "agent.barge_in", "cancelled_turn_id": "..."}` | Confirm server audio stream halted |
| Server → Client | JSON | `{"type": "proof.citation", "citations": [...], "role_safe": true}` | Role-filtered proof pill |
| Server → Client | JSON | `{"type": "action.proposal", "action_id": "...", "readback_text": "...", "expires_in_sec": 90}` | Triggers Confirmation Card (`Haan` / `Nahi`) |
| Server → Client | JSON | `{"type": "action.result", "action_id": "...", "status": "executed", "brief_url": "/briefs/..."}` | Action completion + shareable brief link |
| Server → Client | JSON | `{"type": "metrics.turn", "ttfa_ms": 680, "tool_ms": 42, "estimated_cost_inr": 4.8}` | Real-time HUD latency & ₹/query badge |

---

## 7. Exact Contracts for All 8 ADK Tools

All 8 tools live in `backend/app/agent/tools.py` and are registered on the ADK `Agent`.

| # | Group | Tool Name | Input Schema (Pydantic) | Output Summary & Role-Safety / Gate Behavior |
| :---: | :--- | :--- | :--- | :--- |
| 1 | **Know** | `capability_lookup` | `product: str, capability_key: str, auth_mode: str \| None, connector_version: str \| None` | Queries `CapabilityStore` + `jira_caveats`. Never guesses: returns `status="unverified"` if missing. `code_provenance` stripped for non-devs. |
| 2 | **Know** | `tenant_pack_check` | `tenant_id: str, connector: str` | Calls `TenantClient` to read tenant's deployed PAM & connector versions (e.g., FinBank on `v3.8`) + compares against required capability version (`v3.9`). |
| 3 | **Know** | `search_knowledge` | `query: str, top_k: int = 5` | Cross-lingual vector search (`VectorStore`) across approved field notes, release manifests, and sanitized Jira caveats. |
| 4 | **Act** | `stage_pack` | `tenant_id: str, connector: str, target_version: str, confirmation_token: str` | **Gated (`CONFIRMED` required).** Calls `StagingPortalClient` to stage signed pack on tenant staging env (e.g., `FinBank-Staging`). |
| 5 | **Act** | `send_compat_brief` | `tenant_id: str, recipient_email: str, product: str, connector: str, summary_points: list[str], confirmation_token: str` | **Gated (`CONFIRMED` required) + DLP scanned.** Renders verified compatibility brief artifact (`/briefs/{id}`) and sends via `MailerSlackClient`. |
| 6 | **Act** | `create_rfe_ticket` | `product: str, connector: str, requested_capability: str, owner_handle: str, confirmation_token: str` | **Gated (`CONFIRMED` required).** Files pre-scoped RFE ticket via `TicketingClient` assigned to `CODEOWNERS` maintainer. |
| 7 | **Route** | `find_code_owner` | `connector_or_path: str` | Parses `CODEOWNERS` rules for exact path/glob match; returns role-safe `owner_handle` & team channel (strips raw internal repo paths for partner/support where needed). |
| 8 | **Learn** | `save_field_note` | `product: str, connector: str, auth_mode: str \| None, note_text: str` | Inserts a `field_voice_note` into `review_queue` (`status="pending"`). Never mutates live `capabilities` directly until a `security_lead` approves it in the Console. |

> **Note on Proposal Helper:** A non-mutating internal tool `propose_action(action_type, tenant_id, payload, readback_text)` creates the `PendingAction` record and pushes the `action.proposal` UI/voice read-back card so the user can say `"Haan"` before any of Tools #4–#6 execute.
