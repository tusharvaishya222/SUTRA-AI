# Sutra

**A voice agent that answers product compatibility questions from the code itself, in Hinglish, Hindi or English.**

Support engineers, field engineers and solution engineers are often asked on live calls whether a product works with a customer's setup. Public docs lag behind releases and miss edge cases, so the answer usually needs a core developer. Sutra gives these engineers a hands-free voice agent that checks the product's source code, known caveats and the customer's installed versions, and answers with citations that match the caller's role. It can also stage an upgrade, email a compatibility brief or file a feature request, but only after the caller confirms out loud.

## Features

- **Answers from code, not docs.** Sutra builds a `feature × version × config × capability` graph from a product repository (manifests, connector code, in-repo docs and `CODEOWNERS`) and checks it against Jira caveats and the customer tenant's installed packs before it answers.
- **Speaks the caller's language.** Real-time voice over Gemini Live, with replies in Hinglish (Latin script), Hindi or English. Callers can cut in mid-answer (barge-in), and the agent stops and listens.
- **Role-safe citations.** Support and field roles hear release and ticket citations only (for example `pg-connector v3.9 · Jira PAM-4821`). Core developers also get `file:line` provenance. Tool output is filtered before it reaches the model, and a DLP scanner checks text and speech on the way out.
- **Spoken confirmation gate.** Actions that change anything (staging a pack, sending a client brief, filing an RFE) are first proposed and read back. They run only when the caller says yes ("Haan") to that exact proposal, within a short time window. "Nahi" cancels, and direct calls are refused.
- **Honest when it can't verify.** If the code, graph and caveats don't support an answer, Sutra says so and offers to file an RFE with the right code owner instead of guessing.
- **Drift detection on PR merges.** GitHub PR webhooks are compared against in-repo docs to flag where docs and code disagree. Drift alerts and repository syncs appear in a governance console for review.
- **Governance console.** Security leads review synced repositories, approve or reject new capability records, and fix or ignore drift alerts. Every action is role-checked.

## How it works

```
Browser (Next.js PWA)                     Backend (FastAPI)                       Enterprise systems
  /voice   mic + playback  ── PCM16 WS ──▶  Voice gateway ──▶ Gemini Live (ADK)    Jira / ServiceNow
  /console governance UI   ── REST ──────▶  Console & webhook APIs                 Tenant CRM
  /briefs  sent briefs                      Sutra Decision Agent (8 tools)  ──────▶ Staging portal
                                            ACL projection · DLP · confirm gate    Mailer / Slack
                                            Capability graph (SQLite)
                                            Repo scanner ◀── product repo (sparse checkout)
```

The Decision Agent is built with the Google Agent Development Kit (ADK) and uses eight tools: `capability_lookup`, `tenant_pack_check`, `search_knowledge`, `scan_repo`, `propose_action`, `execute_confirmed_action`, `find_code_owner` and `save_field_note`. The three mutating actions are reachable only through `propose_action` followed by a spoken confirmation and `execute_confirmed_action`.

The same agent can also run on Vertex AI Agent Engine. There it calls the backend's `/api/agent-tools/*` endpoints with a shared key, and the backend maps each user to a role from its own directory before applying the same access rules.

The reference product is [`openbao/openbao`](https://github.com/openbao/openbao) (MPL-2.0), an open-source secrets and credential rotation engine. Sutra reads its PostgreSQL, MySQL, Cassandra, Valkey, InfluxDB and SSH connector code and docs. Any other public repository can be synced from the console.

### Real and mocked integrations

| System | In this repository |
| :--- | :--- |
| Product source code and GitHub PRs | Real: sparse checkout of `openbao/openbao`, plus GitHub PR webhooks |
| Google Cloud | Real when configured: Gemini Live on Vertex AI, Vertex AI Agent Engine, Cloud Run, Secret Manager, Cloud Build, Artifact Registry |
| Jira / ServiceNow caveats and RFEs | Mocked in `mock-services` (ticket citations are labelled "(mock)"). Live Atlassian Jira & Confluence integration is available separately via the [Sutra for Jira Forge extension](#ecosystem-extension-sutra-for-jira) |
| Slack threads and alerts | Mocked in `mock-services` |
| Tenant CRM and entitlements | Mocked in `mock-services` (four sample tenants) |
| Release and staging portal | Mocked in `mock-services`, records confirmed `stage_pack` actions |
| Brief mailer | Mocked in `mock-services`. Sent briefs are viewable at `/briefs?id=<BRIEF_ID>` |
| Gemini Enterprise | Not connected. The Agent Engine agent and the role directory (`GEMINI_ENTERPRISE_ROLE_MAP`) can be used by a Gemini Enterprise app, but no app is registered |

Text extraction and drift classification use deterministic local rules by default (`TEXT_LLM_PROVIDER=local`). Set `TEXT_LLM_PROVIDER=vertex` to use Gemini models instead.

## Tech stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, WebSockets, Pydantic, aiosqlite, Google ADK, Google GenAI SDK, NumPy (audio DSP). Managed with `uv`.
- **Frontend:** Next.js 15, React 19, TypeScript, Tailwind CSS 4, lucide-react. Managed with `pnpm`.
- **Mock enterprise services:** a separate FastAPI app (`mock-services/`).
- **AI:** Gemini Live native audio through ADK on Vertex AI; optional Gemini text models for extraction and drift.
- **Data:** SQLite capability graph, seeded from the synced repository and JSON fixtures.
- **Testing:** pytest, Ruff, Vitest, Testing Library, Playwright.
- **Deployment:** Docker, Cloud Build, Cloud Run, Vertex AI Agent Engine, Secret Manager.

## Repository layout

| Path | Contents |
| :--- | :--- |
| `backend/` | FastAPI app: voice gateway, Decision Agent and tools, ACL/DLP/confirmation, console, webhooks |
| `frontend/` | Next.js PWA: voice UI (`/voice`), governance console (`/console`), brief viewer (`/briefs`) |
| `mock-services/` | Mock Jira, Slack, tenant CRM, staging portal and mailer |
| `fixtures/` | Synthetic enterprise data, labelled drift PRs, audio benchmark fixtures |
| `infra/` | Dockerfiles, Cloud Build configs and GCP deploy scripts |
| `scripts/` | Local setup, dev stack, repository sync, E2E and Live check runners (PowerShell and Python) |
| `tests/` | Unit, integration, security, benchmark, Playwright E2E and demo specs |
| `docs/` | Architecture, testing guide and design notes |

## Getting started

### Prerequisites

- Git
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you)
- Node.js 22 or newer, and `pnpm`
- For live voice only: a Google Cloud project with Vertex AI enabled, and `gcloud auth application-default login`

### Quick setup on Windows

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-local.ps1   # deps, .env, openbao checkout, seeded DB
powershell -ExecutionPolicy Bypass -File scripts\dev-local.ps1     # mock services, backend and frontend
```

### Manual setup (any OS)

```bash
# 1. Dependencies
uv sync --directory backend --all-groups --python 3.12
uv sync --directory mock-services --python 3.12
pnpm --dir frontend install --frozen-lockfile

# 2. Configuration
cp .env.example .env

# 3. Read-only sparse checkout of the reference product
git clone --depth 1 --filter=blob:none --sparse https://github.com/openbao/openbao.git .cache/openbao-repo
git -C .cache/openbao-repo sparse-checkout set --no-cone /CODEOWNERS /CHANGELOG.md \
  /internal/builtin/database/ /internal/builtin/logical/ssh/ \
  /website/content/docs/secrets/databases/ /website/content/docs/secrets/ssh/

# 4. Seed the capability graph
(cd backend && uv run python -m app.seed)
```

### Run the stack

Start each service in its own terminal:

```bash
(cd mock-services && uv run uvicorn app.main:app --host 127.0.0.1 --port 8010)
(cd backend && MOCK_SERVICES_URL=http://127.0.0.1:8010 uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload)
pnpm --dir frontend dev
```

Then open:

- Voice UI: http://127.0.0.1:3000/voice
- Governance console: http://127.0.0.1:3000/console
- Backend health: http://127.0.0.1:8000/healthz
- Mock services state: http://127.0.0.1:8010/inspection/state

In the default `mock` mode, everything runs locally with no cloud calls and a scripted voice engine. Try asking, for example: *"FinBank pe Postgres sixteen, scram-sha-256 password rotation chalega kya?"*

### Live voice with Gemini

Run the backend in `hybrid` mode to keep local data and mock services but use Gemini Live for voice:

```bash
cd backend
SUTRA_ENV=hybrid VOICE_LIVE_ENABLED=true \
GOOGLE_GENAI_USE_VERTEXAI=true GOOGLE_CLOUD_PROJECT=<your-gcp-project> GOOGLE_CLOUD_LOCATION=us-central1 \
GEMINI_LIVE_MODEL=gemini-3.8-live MOCK_SERVICES_URL=http://127.0.0.1:8010 \
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Windows, `scripts\start-rehearsal.ps1` starts all three services in this mode with low session caps. Use wired headphones for the best barge-in behaviour.

## Configuration

All settings are environment variables, documented in [`.env.example`](.env.example). The main ones:

| Variable | Purpose |
| :--- | :--- |
| `SUTRA_ENV` | `mock` (local only), `hybrid` (local data + Gemini Live) or `gcp` |
| `MOCK_SERVICES_URL` | Base URL of the mock enterprise services |
| `NEXT_PUBLIC_BACKEND_URL`, `NEXT_PUBLIC_WS_URL` | Backend URLs used by the browser |
| `OPENBAO_REPO_DIR` | Path to the synced product repository |
| `GEMINI_LIVE_MODEL`, `VOICE_LIVE_ENABLED`, `GEMINI_LIVE_LANGUAGE` | Live voice model and options |
| `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | Vertex AI access |
| `TEXT_LLM_PROVIDER` | `local` rules or `vertex` Gemini models for extraction and drift |
| `CONFIRMATION_TTL_SECONDS` | How long a proposed action waits for a spoken yes |
| `DEMO_PERSONAS` | Roles allowed to open a session |
| `MAX_VOICE_SESSION_SEC`, `LIVE_IDLE_SEC`, `MAX_LIVE_SESSIONS`, `MAX_LIVE_SESSIONS_PER_USER`, `SESSION_REQUESTS_PER_MIN` | Limits on paid Live sessions |
| `SUTRA_HOSTED`, `STATIC_DIR` | Hosted mode: single origin with the exported frontend |
| `SUTRA_JWT_SECRET`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_TOKEN` | Secrets. Replace the development placeholders before hosting |
| `AGENT_SERVICE_KEY`, `GEMINI_ENTERPRISE_ROLE_MAP`, `GEMINI_ENTERPRISE_DEFAULT_ROLE` | Agent Engine tool endpoints and the server-side role directory |

Never commit real secrets or Google credentials. Live access uses Application Default Credentials from your own profile.

### Roles

| Role | Hears code provenance | Can stage packs and file RFEs | Console actions |
| :--- | :---: | :---: | :--- |
| `core_dev` | Yes | Yes | Drift details, fix drift, sync repositories |
| `security_lead` | Yes | Yes | Above, plus ignore drift and approve or reject review items |
| `l2_support` | No | Yes | Views the drift summary |
| `support_engineer`, `field_se` | No | Yes | No |
| `partner_tech` | No | No (can send briefs) | No |

## Testing

```bash
# Backend: unit, integration, security and benchmark tests, plus lint
(cd backend && uv run pytest -q && uv run ruff check app ../tests ../scripts)

# Frontend: types, lint and unit tests
pnpm --dir frontend exec tsc --noEmit
pnpm --dir frontend lint
pnpm --dir frontend test

# Playwright E2E against a running stack
E2E_BASE_URL=http://127.0.0.1:3000 E2E_MOCK_URL=http://127.0.0.1:8010 pnpm --dir frontend test:e2e
```

Some backend tests need the `.cache/openbao-repo` checkout. Tests marked `live` need real Gemini access and are skipped by default. On Windows, `scripts\run-e2e.ps1` starts the stack and runs the Playwright suite in one step. See [docs/07-TESTING-GUIDE.md](docs/07-TESTING-GUIDE.md) for hosted-mode and Gemini Live checks.

## Deployment

- **Cloud Run (single origin):** `infra/scripts/deploy-live.ps1` builds `infra/Dockerfile.live` with Cloud Build and deploys one service that serves the exported frontend, the API and the voice WebSocket. Run it with `-DryRun` first to print the plan.
- **Vertex AI Agent Engine:** `infra/scripts/deploy-agent-engine.py` deploys the Decision Agent. `infra/scripts/agent-engine-smoke.py` checks that each role gets the right level of detail.

Keep deployed URLs and access keys out of the repository.

## Ecosystem Extension: Sutra for Jira

Sutra's 6-role RBAC, Layer 2 DLP redaction, two-phase confirmation gate, and 40-capability catalog also run natively inside Atlassian Cloud as an Atlassian Forge app (**Sutra for Jira**):

- **Rovo Governance Agent & Skill:** Resolves the caller's role from server-verified Forge context, answers compatibility and caveat questions with role-scoped redaction, and requires explicit confirmation before executing write actions.
- **Native Jira & Confluence actions:** Creates real Jira RFE issues (`create_rfe_ticket`) and publishes Confluence compatibility briefs (`send_compat_brief`), with structured audit trails stored in Forge Storage.
- **Atlassian Rovo MCP:** Exposes six governed `sutra-mcp` tools with a consistent, audited JSON envelope.
- **Zero-setup demo seeder & optional live voice panel:** Site admins can seed or reset the 40-capability dataset in one click from **Sutra Governance Settings**; the optional Voice panel connects to the same Sutra live voice relay with automatic fallback when offline.

- **Try it on your Atlassian Cloud site:** [Install Sutra for Jira (Jira & Confluence)](https://developer.atlassian.com/console/install/e5d1d226-0b66-4740-af60-2f77a14685fc?signature=AYABeNIpGACNdxV7ihI4KLuFiU0AAAADAAdhd3Mta21zAEthcm46YXdzOmttczp1cy13ZXN0LTI6NzA5NTg3ODM1MjQzOmtleS83MDVlZDY3MC1mNTdjLTQxYjUtOWY5Yi1lM2YyZGNjMTQ2ZTcAuAECAQB4CxqLTo9l4lqXuFjNim1xJM%2Bp%2F3TVP9xHS2BrU5DRRucB1PiJywBi5rTy8pFBgZ6C%2BwAAAH4wfAYJKoZIhvcNAQcGoG8wbQIBADBoBgkqhkiG9w0BBwEwHgYJYIZIAWUDBAEuMBEEDC81q7Gw3lL%2FfJDlmAIBEIA7PXxPxeXb6zwBRiwHMIHkWpPyHHOMmoj%2FrscbqtuU3Nj%2FiHM66yr1GZt7K1g8CDzUxs%2BBzVA7hYLeeHYAB2F3cy1rbXMAS2Fybjphd3M6a21zOmV1LXdlc3QtMTo3MDk1ODc4MzUyNDM6a2V5LzQ2MzBjZTZiLTAwYzMtNGRlMi04NzdiLTYyN2UyMDYwZTVjYwC4AQICAHi9bVMAkme4qVQX1fQHo6ePw3H40A7cGfz7yrmSfBWMXgF41jNwhsP9oyZ3ExlOihhWAAAAfjB8BgkqhkiG9w0BBwagbzBtAgEAMGgGCSqGSIb3DQEHATAeBglghkgBZQMEAS4wEQQMZMRvBSRuSBXoNBfaAgEQgDsDee139muuqdM%2FsF6b1H2Sj8iPVm8ppK0Ensl1iysJQBFpTnDuplRqNWWjt1Sq1sH1hpL0Eiu0gJ%2FppQAHYXdzLWttcwBLYXJuOmF3czprbXM6dXMtZWFzdC0xOjcwOTU4NzgzNTI0MzprZXkvNmMxMjBiYTAtNGNkNS00OTg1LWI4MmUtNDBhMDQ5NTJjYzU3ALgBAgIAeDYASx0XCjkny4iLV6vz%2BKtEGSGT6kdt0QRpkn6D%2FlVEAVsxsWiSVvqlIImfBVTuET8AAAB%2BMHwGCSqGSIb3DQEHBqBvMG0CAQAwaAYJKoZIhvcNAQcBMB4GCWCGSAFlAwQBLjARBAz%2FD1GiKZOQEtUdiOICARCAOzOawl%2FvN%2Fup56AECO7H89Caz6nwSJ0jB9fMfc8IuAa5Dqd4TFpaqH%2Bbassykugeusjk%2F7FmHAfisGxIAgAAAAAMAAAQAAAAAAAAAAAAAAAAABF5BvlgKnVJQXUZYFm1wjz%2F%2F%2F%2F%2FAAAAAQAAAAAAAAAAAAAAAQAAADLBqBkJMpARDJk5AJTgXEeGwKPMPURa9naobn6ANSoMZ5eIHZ7fyxYaxi1uIDH2EcYoJHbnqU0hNn6kGHjZ8DrYv1A%3D&product=confluence&product=jira)
- **Privacy policy:** [Sutra for Jira Privacy Policy](https://mohitshahdadpuri.github.io/sutra-for-jira/privacy.html)

## Documentation

- [Architecture and design](docs/01-ARCHITECTURE-AND-DESIGN.md): diagrams, ports and adapters, schemas, access control and DLP, the confirmation state machine, the WebSocket audio protocol and tool contracts.
- [Testing guide](docs/07-TESTING-GUIDE.md): offline suites, hosted-mode smoke tests and Gemini Live checks.

## License

Licensed under the Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
