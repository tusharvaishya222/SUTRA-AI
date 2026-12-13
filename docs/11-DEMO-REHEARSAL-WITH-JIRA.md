# 11 — Demo Rehearsal with Jira (Option A)

When asked to **“Run a sutra demo rehearsal with jira”**, use this runbook from the repository root on a Windows desktop. Save the Atlassian sign-in if needed, then run the rehearsal in Step 2. Use Step 3 for a full recording when requested.

## Prerequisites

- Windows PowerShell, Google Chrome, Node.js, and the frontend dependencies installed with pnpm.
- Headphones to keep Sutra’s voice from looping back into the microphone.
- An Android phone connected over USB for the prompter. Enable USB debugging, approve the computer on the phone, and check that `adb devices` lists it as `device`. The runner opens the prompter via `adb reverse`.
- The hosted Sutra base URL (`<SUTRA_LIVE_URL>`) and the Atlassian Jira site base URL (`<YOUR_JIRA_SITE_URL>`). Use an Atlassian account that can view the demo issue (default `SUT-8`).
- If showing Voice Spike, get its path on the Jira site (`<VOICE_SPIKE_PATH>`, for example `/jira/apps/<appId>/<envId>`) and confirm the same account can open it.
- For recording, open Xbox Game Bar with **Win+G**. Under **Capture settings**, turn on **Capture audio** for **All** (system + mic).

Replace the quoted placeholders with your values before running the commands. If you’re skipping Voice Spike, omit the entire `-JiraVoicePath "<VOICE_SPIKE_PATH>"` argument.

## Step 1 — Save the Jira login

Run once per Atlassian session, or whenever the saved session expires.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -SaveJiraLogin -JiraSiteUrl "<YOUR_JIRA_SITE_URL>"
```

Sign in to Atlassian in the Chrome window. Once Jira is open, return to the terminal and press Enter. The runner saves the sign-in state to `.cache/jira-auth.json` and closes Chrome. You can supply `-JiraAuthState` to use a different local file. Pass the same path to the rehearsal and recording commands.

## Step 2 — Rehearse

```powershell
powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -Rehearse -Windowed -Url "<SUTRA_LIVE_URL>" -JiraSiteUrl "<YOUR_JIRA_SITE_URL>" -JiraIssueKey SUT-8 -JiraVoicePath "<VOICE_SPIKE_PATH>"
```

Watch the phone after the countdown and say each line when the cue turns red. The runner types the app inputs after their speaking cues. Recording is off. Confirm the Jira issue and optional Voice Spike page appear after the core developer scene, then look for **8 / 8 · Built on** and **Rehearsal complete**.

## Step 3 — Record

```powershell
powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -Url "<SUTRA_LIVE_URL>" -JiraSiteUrl "<YOUR_JIRA_SITE_URL>" -JiraIssueKey SUT-8 -JiraVoicePath "<VOICE_SPIKE_PATH>"
```

The runner opens Chrome full-screen, starts Game Bar recording after the five-second phone countdown, and stops it after the closing card. Say each line at the red cue. If the mic misses an app input, the runner types it. Find the video in `Videos\Captures`.

## Scenes

| Scene | What to look for |
| --- | --- |
| 1 — The question | Narrate the support engineer’s problem over the landing page, then start the Gemini Live call. |
| 2 — FinBank Postgres 16 and SCRAM | Ask about password rotation in Hinglish, interrupt for the version numbers (v3.8 installed, v3.9 required), review or edit the English client brief when available, and approve staging by voice. |
| 3 — Oracle pluggable databases | Ask about re-syncing passwords with the vault, then decline the proposed upgrade. The card disappears and the app reports the cancellation. |
| 4 — AcmeBank InfluxDB | Ask about monthly rotation of monitoring tokens. Sutra confirms support on v3.9. |
| 5 — MongoDB 7 | Sutra says support is unverified and files an RFE with the code owner after spoken approval. |
| 6 — Source provenance | Switch to the core developer role, ask where the SCRAM fix lives, and show the OpenBao Go file and line number. |
| 7 — Atlassian Jira extension | **7a** opens the demo issue with the “Sutra for Jira (Atlassian Forge + Rovo)” caption. Read the phone voice-over about six-role RBAC, DLP redaction, and the confirmation gate with the Sutra mic off. **7b**, when configured, opens the Voice Spike page under “Live Voice inside Jira”. Otherwise, the issue stays on screen for the full scene. |
| 8 — Built on | Return to Sutra for the closing card with Gemini Live, ADK on Vertex AI Agent Engine, and the native Atlassian Forge extension. Agent Engine identity-check evidence appears if a successful smoke report was supplied with `-AgentEngineProof`. |

## Troubleshooting

- **Jira asks for sign-in.** Re-run Step 1 if the Atlassian session expired. If the runner warned that the sign-in file was missing, save it first and check that both commands use the same `-JiraAuthState` if you supplied one. The rehearsal or recording can continue even if Jira shows a sign-in page.
- **Jira or the Voice Spike iframe is slow.** The runner logs the delay and continues to the close. Verify the issue and optional Voice Spike path in Chrome before repeating the rehearsal.
- **Keep credentials local.** `.cache/jira-auth.json` stays on your machine and is gitignored through `.cache/`. Never commit secrets, private URLs, or browser session data.
- **Run the Sutra-only demo.** Omit `-JiraSiteUrl` to get the original seven scenes, labels, and closing card.
