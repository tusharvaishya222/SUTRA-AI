# 08 — Demo Video Script (1–2 minutes, matches the 13 Dec 2026 build)

Scene-by-scene script for the Build with Google Gemini resubmission video. Every line here shows something the current build does; nothing is claimed that has not been measured.

> [!IMPORTANT]
> **Gemini Enterprise, status quo (13 Dec 2026): not registered.** The video shows the ADK agent on Gemini Live and Vertex AI Agent Engine only. Do not show or say a Gemini Enterprise integration.

## Before you record

- Record from `main`. Since PR #1 (13 Dec 2026) it has the review fixes and the product items, so the proof pill says "(mock)" and the repo-sync review item exists.
- Run it locally with real Gemini Live: `powershell -ExecutionPolicy Bypass -File scripts\start-rehearsal.ps1`, then open `http://127.0.0.1:3000/voice` in Chrome with **wired headphones**. A local run is needed for scene 6, because the hosted demo only syncs `openbao/openbao`.
- Quiet room. Don't switch on the simulated noise profile: it only affects the offline mock engine, not Gemini Live.
- Scene 3 (the honest RFE answer, Live case C8) has not been run live yet. Try it once before recording; if Sutra doesn't say it can't verify and show the RFE card, cut scene 3.
- Record scene 6 last. A sync points Sutra's code scans at the synced repo for every user until the server restarts, so voice answers recorded after it would cite that repo. Before another take, sync `https://github.com/openbao/openbao.git` again or restart `start-rehearsal.ps1`.
- Speak each line as written. A typed line is fine as a fallback, but say on screen that it was typed.

## Scenes

| # | Time | Screen | What you say / do | What viewers should notice |
| :- | :- | :- | :- | :- |
| 1 | 0:00–0:10 | `/voice`, FinBank (PAM 5.4), role **Support engineer** | Voice-over: "Field engineers at banks need to know, on the spot, whether a PAM connector supports their database. Sutra answers by voice, in Hinglish, from the product's own code and tickets." | Tenant and role are visible. |
| 2 | 0:10–0:35 | `/voice` | Ask: *"FinBank pe Postgres sixteen, scram-sha-256 password rotation chalega kya?"* While Sutra answers, interrupt: *"Ruko. Sirf version batao."* | Audio stops at once (barge-in). The answer says FinBank is on pg-connector v3.8 and needs v3.9. The **Answered in X s (tools Y s)** badge shows the measured time. The proof pill reads `pg-connector v3.9 · Jira PAM-4821 (mock)`. |
| 3 | 0:35–0:50 | `/voice` | Ask: *"CockroachDB 23 pe password rotation chalega kya?"* | Sutra says it could not verify support and shows the RFE card for the code owner. No guessed answer. |
| 4 | 0:50–1:10 | `/voice`, confirmation card | When Sutra reads back a proposal, say *"Nahi."* Then ask: *"Theek hai, v3.9 FinBank staging pe stage karne ka proposal do."* When it reads that back, say *"Haan, stage kar do."* | "Nahi" cancels; nothing runs without "Haan". After "Haan", the staging receipt appears (this is the flow that passed in the 5 Dec rehearsal). If Sutra also proposed the client brief, open its link: a client-ready matrix with no raw code. |
| 5 | 1:10–1:20 | Role switcher → **Core developer** | Ask the PG 16 question again (or point to the proof). | Developers see `file:line` provenance in `openbao/openbao`; the support engineer never did. |
| 6 | 1:20–1:45 | `/console` | As **Core developer**: replay a real merged OpenBao PR in **Real PR replay** and show the drift result. Then sync a small public repo that has code or Markdown files (`.py`, `.ts`, `.tsx`, `.go`, `.md`), for example `https://github.com/octocat/Spoon-Knife`, in **GitHub repo sync**. A repo with none of those (such as `octocat/Hello-World`) indexes nothing and queues no review item. Switch to **Security lead**, open **Review queue**, and approve the **Repo code sync** item. | Code from someone else's repo doesn't count as evidence until a security lead approves it. |
| 7 | 1:45–2:00 | Title card | Voice-over: "Sutra runs on Gemini Live and an ADK agent deployed on Vertex AI Agent Engine. Jira, Slack, staging and mail are mock services, so every action is safe to replay. Median time to first audio in our rehearsal: 1.7 seconds." | Measured numbers only. Gemini Enterprise is not mentioned as integrated. |

## Numbers you may say

- Median **1.7 s** to first audio (M2 rehearsal, quiet room). Do not call it sub-second.
- Barge-in audio flush **~80 ms**.
- Drift on 42 real OpenBao PRs with the offline rules: F1 **0.35**. Only say it if you also say it is the rules baseline; the Gemini run is not done.

## Automated hosted runner (`scripts/record-demo.ps1`)

The repo also has a runner that drives the hosted link (`sutra-live`) in Chrome, shows the lines on a phone prompter and starts and stops the Game Bar recording itself. It does **not** follow the scenes above. Its own six steps are:

1. Landing page.
2. Ask *"PG 16 md5_tls rotation chalega?"*, then barge in with *"Ruko—auth scram-sha-256 hai!"*.
3. Edit the client brief on the card, approve with *"Haan bhej do"*, open the brief.
4. Ask *"CockroachDB 24 kerberos_fips rotation FinBank pe milega?"*, get the unverified answer and RFE card, decline with *"Nahi"*.
5. Console: provenance for core developers, then **Real PR replay** of OpenBao PR #1923.
6. Agent Engine proof caption, only when you pass `-AgentEngineProof` with a successful `agent-engine-smoke.py` report.

It has no repo-sync review scene, because the hosted link only syncs `openbao/openbao`. If you record with this runner, the video won't show scene 6's security-lead approval; record that part locally as above if you want it in. Its captions quote one number only, the measured barge-in time from the app's own badge, and it never mentions Gemini Enterprise. Do a dry run first with `-TypeInputs -Windowed`.

## Cut if short of time

Drop scene 5 first, then scene 3. Keep scenes 2, 4 and 6: they show the voice answer, the confirmation gate and governance.
