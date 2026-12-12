# 04 — Google Cloud (\$100 Credits) & Gemini Enterprise Integration Plan

This runbook details how to transition Sutra from **Mock Mode (`SUTRA_ENV=mock`)** to **Hybrid Validation (`SUTRA_ENV=hybrid`)** and **Full Google Cloud + Gemini Enterprise (`SUTRA_ENV=gcp`)** using your colleague's **\$100 GCP credits** and **Gemini Enterprise access**, while keeping total hackathon spend safely within **\$35–\$60**.

> [!NOTE]
> **Scope update (6 Dec 2026):** the submission uses **Gemini Live on Vertex AI**, Cloud Run hosting, and the **ADK Decision Agent deployed to Vertex AI Agent Engine** (section 6.2, run from your own project, not a colleague's). The agent reads its backend key from Secret Manager and stages through the bucket `sutra-artifacts-<project>`. **Gemini Enterprise registration (section 7) is not done; status quo on 12 Dec 2026 is still not registered:** the project has no Gemini Enterprise app, and section 7 is a plan, not a record of something done. Cloud SQL, BigQuery and the other GCS uses below are **not** part of the submission. Check the deployed agent with `infra/scripts/agent-engine-smoke.py <reasoningEngines resource path>`. See also [06-GEMINI-LIVE-STATUS-M1-M2.md](06-GEMINI-LIVE-STATUS-M1-M2.md).

> [!IMPORTANT]
> **Real vs. Permanent Mock Boundary in GCP:**
> - **Real integrations in Phase 2/3:** **`openbao/openbao`** (or team GitHub fork PR webhooks), **Google Cloud** (Vertex AI / Gemini Live, Gemini 4 Hydrogen, Gemini 4 Neon, Gemini Embeddings, Cloud Run, Cloud SQL `pgvector`, GCS, BigQuery, Secret Manager, Vertex AI Agent Engine), and **Gemini Enterprise**.
> - **Permanent Mock microservices (stay mocked in GCP!):** **Jira/ServiceNow**, **Slack**, **Tenant CRM**, **Release/Staging Portal**, and **Brief Mailer** remain deployed as `sutra-mock-services` on Cloud Run—no external SaaS licenses or credentials are needed.

---

## 1. Prerequisites & Windows Workstation CLI Setup

1. **Install Google Cloud CLI (`gcloud`)** on Windows (required only when starting Phase 2/3):
   - Download the official Google Cloud CLI Windows installer (`GoogleCloudSDKInstaller.exe`) and verify in PowerShell:
     ```powershell
     gcloud --version
     gcloud auth login
     gcloud auth application-default login
     ```
2. **No Local Docker Required:**
   - Your workstation does **not** currently have Docker installed. Instead of installing Docker Desktop, use **Google Cloud Build** (`gcloud builds submit`) to build backend and frontend container images remotely in GCP.

---

## 2. Colleague Collaboration & Safe IAM Setup

Do **not** share personal Google account passwords or download broad `Owner` JSON key files. Follow this clean two-person split:

### 2.1 Actions for the Colleague (Billing & Enterprise Owner)
1. **Create a Dedicated Hackathon Project:**
   - Project Name: `Sutra BWG Hackathon`
   - Project ID (example): `sutra-bwg-hackathon`
   - Link it to the **\$100 GCP Credit Billing Account**.
2. **Create a \$100 Budget & Alert Policy IMMEDIATELY (Before Provisioning Paid Services):**
   - Go to **Billing → Budgets & alerts → Create budget**.
   - Target amount: **\$100.00**.
   - Alert thresholds (actual & forecasted): **25% (\$25)**, **50% (\$50)**, **75% (\$75)**, **90% (\$90)**, emailed to both teammates.
3. **Grant Developer IAM Roles to Your Google Account:**
   - Go to **IAM & Admin → IAM → Grant Access** on `sutra-bwg-hackathon` and assign:
     - `roles/aiplatform.user` (Vertex AI & Gemini models + Agent Engine)
     - `roles/run.admin` (Cloud Run services)
     - `roles/cloudsql.admin` (Cloud SQL Postgres provisioning & start/stop)
     - `roles/storage.admin` (GCS buckets)
     - `roles/secretmanager.admin` (Secrets)
     - `roles/cloudbuild.builds.editor` (Remote container builds)
     - `roles/artifactregistry.admin` (Container images)
     - `roles/bigquery.dataEditor` & `roles/bigquery.jobUser` (Telemetry)
     - `roles/iam.serviceAccountUser` & `roles/iam.serviceAccountAdmin` (Runtime SA)
     - `roles/discoveryengine.admin` (Gemini Enterprise agent registration, if in the same project)

---

## 3. \$100 GCP Credit Budget Allocation & Cost-Guard Playbook

Target total spend for full build + feedback benchmarks + live hackathon judging: **\$35–\$60** (leaving **\$40+ safety buffer**).

| GCP Service | Usage Pattern | Est. Spend | Cost-Guard Rule |
| :--- | :--- | :---: | :--- |
| **Vertex AI / Gemini APIs** (Live Audio, Hydrogen, Neon, Embeddings) | Hybrid benchmarks (`FB-01`, `FB-02`), 1× repo ingestion, demo rehearsals, live judging | **\$18–\$30** | Run `FB-02` 100-PR benchmark **once** in Hybrid mode and cache results; cap `MAX_VOICE_SESSION_SEC=300`; enforce daily token circuit breaker in config. |
| **Vertex AI Agent Engine** | Deployed ADK `Sutra Decision Agent` for Gemini Enterprise | **\$5–\$12** | Deploy only in Phase 3; delete obsolete Reasoning Engine revisions after re-deploying. |
| **Cloud Run** (Backend + Voice Gateway + Next.js + Mock Services) | Dev testing + live demo | **\$0–\$3** | Always set `--min-instances=0 --max-instances=3` during dev (free tier covers 2M reqs). Set `--min-instances=1` **only** during the 2-hour live judging window to eliminate cold starts. |
| **Cloud SQL PostgreSQL (`db-f1-micro` + `pgvector`)** | Capability graph + vector store | **\$1–\$4** | **BIGGEST COST TRAP:** Running 24/7 costs ~\$10–\$15/mo. Use `infra/scripts/db-start-stop.ps1` to stop the instance overnight (`--activation-policy=NEVER`) so you only pay for active dev/demo hours! |
| **Cloud Storage + Artifact Registry + Cloud Build** | Briefs, manifests, container images | **\$0–\$2** | Stay under 5 GB GCS & 120 Cloud Build min/day free tier; set Artifact Registry cleanup policy to keep only the **3 most recent images**. |
| **BigQuery + Cloud Logging + Secret Manager** | Telemetry & secrets | **\$0–\$1** | Well inside always-free tiers (10 GB BQ storage, 1 TB queries/mo, 6 active secrets). |
| **Total Estimated Spend** | | **\$24–\$52** | **Well under \$100 credit cap** |

### Hard Cost-Safety Controls in App Config
- `MAX_VOICE_SESSION_SEC=300` (auto-closes forgotten WebSocket tabs after 5 minutes).
- `MAX_DAILY_DRIFT_LLM_CALLS=250` (prevents runaway GitHub webhook retry loops).
- Never point automated `pytest` CI loops at live Gemini APIs—run `pytest` in `SUTRA_ENV=mock`, and run `FB-01`/`FB-02` live benchmarks manually with `-m benchmark --live-gcp`.

---

## 4. GCP API Enablement & Resource Provisioning

Run these commands once on `sutra-bwg-hackathon` (prefer `us-central1` for lowest-latency Gemini Live + Vertex AI Agent Engine availability; adjust if your Gemini Enterprise app is pinned to `global` or `asia-south1`):

```powershell
$PROJECT_ID = "sutra-bwg-hackathon"
$REGION = "us-central1"
gcloud config set project $PROJECT_ID

# 1. Enable required APIs
gcloud services enable `
  aiplatform.googleapis.com `
  run.googleapis.com `
  sqladmin.googleapis.com `
  storage.googleapis.com `
  secretmanager.googleapis.com `
  bigquery.googleapis.com `
  discoveryengine.googleapis.com `
  cloudbuild.googleapis.com `
  artifactregistry.googleapis.com `
  logging.googleapis.com `
  monitoring.googleapis.com

# 2. Dedicated least-privilege runtime Service Account
gcloud iam service-accounts create sutra-runtime-sa --display-name="Sutra Runtime SA"
$SA_EMAIL = "sutra-runtime-sa@$PROJECT_ID.iam.gserviceaccount.com"

foreach ($ROLE in @(
  "roles/aiplatform.user",
  "roles/cloudsql.client",
  "roles/storage.objectAdmin",
  "roles/secretmanager.secretAccessor",
  "roles/bigquery.dataEditor",
  "roles/logging.logWriter"
)) {
  gcloud projects add-iam-policy-binding $PROJECT_ID --member="serviceAccount:$SA_EMAIL" --role="$ROLE"
}

# 3. Artifact Registry, GCS Bucket & BigQuery Telemetry Dataset
gcloud artifacts repositories create sutra-repo --repository-format=docker --location=$REGION
gcloud storage buckets create "gs://sutra-artifacts-$PROJECT_ID" --location=$REGION --uniform-bucket-level-access
bq mk --dataset --location=US "$PROJECT_ID`:sutra_telemetry"

# 4. Cloud SQL PostgreSQL 16 (smallest tier; stop overnight!)
gcloud sql instances create sutra-pg `
  --database-version=POSTGRES_16 `
  --tier=db-f1-micro `
  --region=$REGION `
  --storage-size=10GB `
  --storage-auto-increase

gcloud sql databases create sutra --instance=sutra-pg
gcloud sql users set-password postgres --instance=sutra-pg --password="CHANGE_ME_STRONG_PASSWORD"

# 5. Secret Manager entries (store values securely)
"CHANGE_ME_JWT_SECRET" | gcloud secrets create SUTRA_JWT_SECRET --data-file=-
"CHANGE_ME_WEBHOOK_SECRET" | gcloud secrets create GITHUB_WEBHOOK_SECRET --data-file=-
```

> **Enable `pgvector`:** Connect once via Cloud SQL Auth Proxy or Cloud Shell (`gcloud sql connect sutra-pg --user=postgres --database=sutra`) and execute:
> ```sql
> CREATE EXTENSION IF NOT EXISTS vector;
> ```

### Start/Stop Helper (`infra/scripts/db-start-stop.ps1`)
```powershell
param([ValidateSet("start", "stop")][string]$Action)
$Policy = if ($Action -eq "start") { "ALWAYS" } else { "NEVER" }
gcloud sql instances patch sutra-pg --activation-policy=$Policy --quiet
```

---

## 5. Zero-Friction Cutover: `mock` → `hybrid` → `gcp`

Only `.env` values change—zero application code rewrites.

| Environment Variable | `SUTRA_ENV=mock` (Phase 1) | `SUTRA_ENV=hybrid` (Phase 2) | `SUTRA_ENV=gcp` (Phase 3) |
| :--- | :--- | :--- | :--- |
| `SUTRA_ENV` | `mock` | `hybrid` | `gcp` |
| `GOOGLE_GENAI_USE_VERTEXAI` | `FALSE` | `TRUE` | `TRUE` |
| `GOOGLE_CLOUD_PROJECT` | *(unused)* | `sutra-bwg-hackathon` | `sutra-bwg-hackathon` |
| `GOOGLE_CLOUD_LOCATION` | *(unused)* | `us-central1` | `us-central1` |
| `GEMINI_LIVE_MODEL` | `mock-live` | *(project active Live model ID)* | *(project active Live model ID)* |
| `GEMINI_CODE_MODEL` | `mock-hydrogen` | *(project active Hydrogen / Pro ID)* | *(project active Hydrogen / Pro ID)* |
| `GEMINI_FAST_MODEL` | `mock-neon` | *(project active Neon / Flash ID)* | *(project active Neon / Flash ID)* |
| `GEMINI_EMBEDDING_MODEL` | `mock-embed` | `gemini-embedding-001` | `gemini-embedding-001` |
| `DATABASE_URL` | `sqlite+aiosqlite:///./sutra.db` | `sqlite+aiosqlite:///./sutra.db` | `postgresql+asyncpg://...` (Cloud SQL) |
| `ARTIFACT_BUCKET` | `./data/artifacts` | `./data/artifacts` | `gs://sutra-artifacts-sutra-bwg-hackathon` |
| `MOCK_SERVICES_URL` | `http://localhost:8010` | `http://localhost:8010` | `<mock-services-url>` |

### Cutover Smoke Checklist
1. **After switching to `hybrid`:** Run `uv run --directory backend pytest tests/benchmarks/test_fb01_noisy_hinglish.py -m benchmark` and `test_fb02_pr_drift_scale.py` to verify live Gemini Live audio latency and Gemini 4 Neon PR drift accuracy.
2. **After switching to `gcp`:** Verify Cloud Run `/healthz`, Cloud SQL migration status, GCS brief write/read, BigQuery telemetry insert, and live WebSocket voice session from deployed frontend URL.

---

## 6. Deploying Services to Cloud Run & Vertex AI Agent Engine

### 6.1 Cloud Run Deployment (Remote Build via Cloud Build)
Note `--timeout=3600` and `--session-affinity` on the backend/voice gateway so long-lived Gemini Live WebSocket streams never drop mid-call:

```powershell
# Deploy Mock Action Services (Staging Portal, Jira, Tenant CRM, Mailer)
gcloud run deploy sutra-mock-services `
  --source ./mock-services `
  --region us-central1 `
  --allow-unauthenticated `
  --min-instances 0 --max-instances 2

# Deploy Sutra Backend + WebSocket Voice Gateway
gcloud run deploy sutra-backend `
  --source ./backend `
  --region us-central1 `
  --service-account "sutra-runtime-sa@sutra-bwg-hackathon.iam.gserviceaccount.com" `
  --add-cloudsql-instances "sutra-bwg-hackathon:us-central1:sutra-pg" `
  --timeout 3600 `
  --session-affinity `
  --min-instances 0 --max-instances 3 `
  --allow-unauthenticated

# Deploy Next.js Frontend (PWA Voice UI + Governance Console)
gcloud run deploy sutra-frontend `
  --source ./frontend `
  --region us-central1 `
  --min-instances 0 --max-instances 2 `
  --allow-unauthenticated
```

### 6.2 Deploying the ADK Decision Agent to Vertex AI Agent Engine (`infra/scripts/deploy-agent-engine.py`)
```python
import os
import vertexai
from vertexai import agent_engines
from app.agent.decision_agent import create_sutra_adk_agent

vertexai.init(
    project=os.environ["GOOGLE_CLOUD_PROJECT"],
    location=os.environ["GOOGLE_CLOUD_LOCATION"],
    staging_bucket=f"gs://sutra-artifacts-{os.environ['GOOGLE_CLOUD_PROJECT']}",
)

root_agent = create_sutra_adk_agent()

remote_agent = agent_engines.create(
    agent_engine=root_agent,
    requirements=[
        "google-adk>=1.0.0",
        "google-genai>=1.0.0",
        "pydantic>=2.0",
        "httpx>=0.27",
        "asyncpg>=0.29",
    ],
    display_name="Sutra Decision Agent",
    description="Role-safe code truth & live ops decision agent with spoken confirmation gates.",
)

print("DEPLOYED RESOURCE PATH:", remote_agent.resource_name)
# Expected format: projects/PROJECT_ID/locations/LOCATION/reasoningEngines/RESOURCE_ID
```

Save the printed `projects/PROJECT_ID/locations/LOCATION/reasoningEngines/RESOURCE_ID` path for Gemini Enterprise registration below.

---

## 7. Gemini Enterprise Integration Runbook (Colleague's Enterprise Access)

Use your colleague's **Gemini Enterprise** workspace access to publish Sutra as a governed enterprise agent alongside Jira/Confluence/Drive ACLs.

### 7.1 Cross-Project IAM (Required if Gemini Enterprise & Agent Engine Are in Different Projects)
If Gemini Enterprise is hosted in the colleague's Enterprise project (`GE_PROJECT_NUMBER`) and Sutra's Vertex AI Agent Engine is hosted in `sutra-bwg-hackathon`:
1. In `sutra-bwg-hackathon`, grant the **Discovery Engine Service Agent** role (`roles/discoveryengine.serviceAgent`) to Gemini Enterprise's service identity:
   ```powershell
   gcloud projects add-iam-policy-binding sutra-bwg-hackathon `
     --member="serviceAccount:service-GE_PROJECT_NUMBER@gcp-sa-discoveryengine.iam.gserviceaccount.com" `
     --role="roles/discoveryengine.serviceAgent"
   ```

### 7.2 Register Sutra in Gemini Enterprise (Google Cloud Console)
Have your colleague (or yourself if granted `roles/discoveryengine.admin`) perform these exact steps:
1. Open **[Google Cloud Console](https://console.cloud.google.com/)** and navigate to **Gemini Enterprise**.
2. Select your target **Gemini Enterprise App** (web workspace).
3. In the left navigation menu of the app, click **Agents** → **`+ Add agent`**.
4. In the *Add an agent* side panel, click **Add** next to **Custom agent via Agent Runtime**.
5. **Configure Authorizations (SSO & Role Propagation):**
   - On the *Authorizations* step, click **Add authorization** and attach your Google Workspace OAuth client / identity forwarding configuration so Sutra receives the authenticated user's email/group claims (`support_engineer` vs `core_dev` vs `security_lead`).
6. **Enter Agent Metadata & Resource Path:**
   - **Display name:** `Sutra Decision Agent`
   - **Description:** `Verify product compatibility across code truth, Jira caveats, and client tenant packs with role-safe proof and confirmation-gated actions.`
   - **Agent Runtime reasoning engine resource path:** Paste the exact path from Section 6.2:
     ```text
     projects/PROJECT_ID/locations/LOCATION/reasoningEngines/RESOURCE_ID
     ```
7. Click **Save** and assign visibility to two test groups:
   - `sutra-support-testers` (mapped to `support_engineer` role)
   - `sutra-dev-testers` (mapped to `core_dev` role)

### 7.3 Enterprise Data Connectors & Strict ACL Verification
- **Hackathon Prototype Scope:** Gemini Enterprise connects directly to Sutra's Vertex AI Agent Engine, which resolves code truth from the synced **`openbao/openbao`** capability graph and routes Jira/Slack/CRM/Staging/Mailer actions to `sutra-mock-services`. Native Gemini Enterprise connectors (Jira, Confluence, Google Drive) remain a documented post-hackathon production extension with document-level ACLs, keeping proprietary source repositories accessible **only** to the offline Knowledge Builder service account.
- **Hackathon Verification Inside Gemini Enterprise Chat:**
  1. Log in as a **Support tester** and ask: *"Is PostgreSQL 16 scram-sha-256 rotation supported for FinBank?"*
     - Verify response cites `pg-connector v3.9` and `Jira PAM-4821 (mock)` with **zero** `plugins/database/postgresql/scram/scram.go` or raw code snippets.
  2. Log in as a **Core Dev tester** and ask the same question:
     - Verify response includes `plugins/database/postgresql/scram/scram.go:<line>`.
  3. Trigger *"Stage v3.9 and send compatibility brief to FinBank"* and verify Sutra demands explicit confirmation before executing against `sutra-mock-services`.
