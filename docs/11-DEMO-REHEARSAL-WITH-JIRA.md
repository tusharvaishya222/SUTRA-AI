# 11 — Demo Rehearsal with Jira (Option A)

When asked to **“Run a sutra demo rehearsal with jira”**, use this runbook from the repository root on a Windows desktop. Use Step 1 to rehearse and Step 2 to record.

## Prerequisites

- Windows PowerShell, Google Chrome, Node.js, and the frontend dependencies installed with pnpm.
- Headphones to keep Sutra’s voice from looping back into the microphone.
- An Android phone connected over USB for the prompter. Enable USB debugging, approve the computer on the phone, and check that `adb devices` lists it as `device`. The runner opens the prompter via `adb reverse`.
- Have the hosted Sutra base URL (`<SUTRA_LIVE_URL>`) ready. Sign into `<YOUR_JIRA_SITE_URL>` in your normal Chrome (the profile you last used), with an account that can view the demo issue (default `SUT-8`). The runner saves no authentication tokens or cookies to disk.
- If showing Voice Spike, get its path on the Jira site (`<VOICE_SPIKE_PATH>`, for example `/jira/apps/<appId>/<envId>`) and confirm the same account can open it.
- For recording, set your screen recorder to capture the full display that shows both browsers, with system audio and microphone enabled.

Replace the quoted placeholders with your values before running the commands. If you’re skipping Voice Spike, omit the entire `-JiraVoicePath "<VOICE_SPIKE_PATH>"` argument.

## Step 1 — Rehearse

```powershell
powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -Rehearse -Windowed -Url "<SUTRA_LIVE_URL>" -JiraSiteUrl "<YOUR_JIRA_SITE_URL>" -JiraIssueKey SUT-8 -JiraVoicePath "<VOICE_SPIKE_PATH>"
```

Watch the phone after the countdown and say each line when the cue turns red. The runner types the app inputs after their speaking cues. Recording is off. Confirm the Jira issue and optional Voice Spike page appear after the core developer scene, then look for **8 / 8 · Built on** and **Rehearsal complete**.

## Step 2 — Record

```powershell
powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -Url "<SUTRA_LIVE_URL>" -JiraSiteUrl "<YOUR_JIRA_SITE_URL>" -JiraIssueKey SUT-8 -JiraVoicePath "<VOICE_SPIKE_PATH>"
```

Passing `-JiraSiteUrl` automatically disables Game Bar auto-record. Start your full-screen recording using your recorder’s Record control or hotkey when the five-second phone countdown ends. Say each line at the red cue. Only your voice is used: the runner never types for you. If a line isn't heard, the phone asks you to say it again. After the closing card, use your recorder’s Stop control or hotkey when the phone says **Done**.

## Scenes

| Scene | What to look for |
| --- | --- |
| 1 — The question | The landing page shows for a moment with no voice-over, then the Gemini Live call starts. |
| 2 — FinBank Postgres 16 and SCRAM | Ask about password rotation in Hinglish, interrupt for the version numbers (v3.8 installed, v3.9 required), review or edit the English client brief when available, and approve staging by voice. |
| 3 — Oracle pluggable databases | Ask about re-syncing passwords with the vault, then decline the proposed upgrade. The card disappears and the app reports the cancellation. |
| 4 — AcmeBank InfluxDB | Ask about monthly rotation of monitoring tokens. Sutra confirms support on v3.9. |
| 5 — MongoDB 7 | Sutra says support is unverified and files an RFE with the code owner after spoken approval. |
| 6 — Source provenance | Switch to the core developer role, ask where the SCRAM fix lives, and show the OpenBao Go file and line number. |
| 7 — Atlassian Jira extension | **7a** opens the demo issue in a separate new window of your normal signed-in Chrome (your existing windows and the Playwright window are left alone) with the “Sutra for Jira (Atlassian Forge + Rovo)” caption. Read the phone voice-over about six-role RBAC, DLP redaction, and the confirmation gate with the Sutra mic off. **7b**, when configured, opens the Voice Spike page as a tab in that same new window under “Live Voice inside Jira”. Otherwise, the issue stays on screen for the full scene. |
| 8 — Built on | The runner returns to Sutra for the closing card with Gemini Live, ADK on Vertex AI Agent Engine, and the native Atlassian Forge extension. Agent Engine identity-check evidence appears if a successful smoke report was supplied with `-AgentEngineProof`. |

## Troubleshooting

- **TODO: clumsy spellings of English words in the transcript.** The speech recogniser sometimes writes English product words in Devanagari, and the transcript converts them by rule when they aren't in the word list in `backend/app/core/hinglish_script.py` (13 Dec recording: "plagaebal detaabeses", "phinbaink ... postagres skrem ... ishoo"). Add those words to the list and redeploy.

- **Jira asks for sign-in.** Sign into `<YOUR_JIRA_SITE_URL>` in your normal Chrome before re-running. The runner saves no authentication tokens or cookies to disk.
- **Jira or Voice Spike is slow.** Verify that the issue and optional Voice Spike path load in Chrome before repeating the rehearsal. The scene advances after its timed cues.
- **Keep credentials local.** Never commit secrets or private URLs.
- **Run the Sutra-only demo.** Omit `-JiraSiteUrl` to get the original seven scenes, labels, and closing card.
