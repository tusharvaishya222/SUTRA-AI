# 10 — Demo video, 2 minutes (draft, built from the 13 Dec mic run)

**Status:** draft for approval. Once approved it replaces the scene table in [08](08-DEMO-VIDEO-SCRIPT.md); the "Before you record" notes in 08 still apply.

Every scene below is a case that passed on the 13 Dec mic runs ([09](09-LIVE-MIC-10-CASES.md)), spoken exactly as written there. Cases left out: 4, 7 and 9 (more yes/upgrade answers, already shown) and 2 (kept as the alternate for scene 4: the upgrade-free workaround, PAM-4655).

- **Runner:** `scripts/record-demo.ps1` drives these scenes against `sutra-live` (`tests/demo/sutra.demo.spec.ts`) and shows each line on the phone prompter. `-TypeInputs` is a dry run with no phone, `-Rehearse` practises with the phone and types every line, and no flag records. Wired headphones, quiet room.
- **Scene 2 brief edit:** when the card shows the English client brief, the runner adds " Cutover planned for Friday." before the "Haan".
- **Never claim:** a Gemini Enterprise integration. It isn't registered.

| # | Time | Case | Screen | You say | Viewers should notice |
| :- | :- | :- | :- | :- | :- |
| 1 | 0:00–0:08 | — | `/voice`, Support engineer · FinBank | Voice-over: "Support engineers on bank calls need to know, on the spot, whether our PAM product works with the customer's setup. Sutra answers by voice, in Hinglish, from the product's own code and tickets." | Tenant and role are visible. |
| 2 | 0:08–0:40 | **1** | `/voice` | "FinBank ke DBA team ne Postgres 16 pe password security tight kar di hai, SCRAM wala setting on kiya hai. Kya hum ab bhi unke database passwords automatically change kar payenge?" While Sutra answers, cut in: "Ruko, bas itna batao: FinBank abhi kis version pe hai aur unhe kaunsa chahiye?" Then: "Theek hai, FinBank staging pe upgrade daal do." When it reads back: "Haan, kar do." | Audio stops when you cut in (**Stopped in X ms** badge; 80 ms on the mic run). The answer: FinBank is on v3.8 and needs v3.9. The proof pill shows `Jira PAM-4821 (mock)`. Nothing runs until "Haan"; then the staging receipt appears. |
| 3 | 0:40–0:55 | **3** | `/voice`, confirmation card | "FinBank ke Oracle mein kuch accounts ke passwords vault se match nahi kar rahe, ye unke pluggable databases pe hai. Kya hum unhe automatically wapas sync kar sakte hain?" Sutra usually puts up the card with its answer; then say "Nahi, pehle customer se baat karta hoon." If no card appears, first say "FinBank ke liye iska upgrade stage karne ka proposal do." Never say "…stage karo" while a card is up: it counts as a yes. | Oracle PDB needs v3.9. "Nahi" cancels the card, and nothing is staged. |
| 4 | 0:55–1:05 | **6** | `/voice` | "AcmeBank ke monitoring wale InfluxDB ke access tokens hum har mahine automatically badal sakte hain kya?" | A plain "yes": AcmeBank is on v3.9. Not every answer is an upgrade. |
| 5 | 1:05–1:25 | **8** | `/voice`, RFE card | "FinBank ki ek nayi team MongoDB 7 laa rahi hai. Unke database passwords bhi hum manage kar payenge?" When it reads back: "Haan, code owner ko request bhej do." | Sutra says it can't verify support. It doesn't guess and doesn't say "unsupported". An RFE goes to the code owner (mock Jira, `RFE-… (mock)`). |
| 6 | 1:25–1:45 | **10** | Role switcher → **Core developer** | "Main core team se hoon. FinBank wala Postgres SCRAM rotation issue code mein kahan fix hua hai?" | A developer hears the file and line and sees `file:line` in the real `openbao/openbao`. The support engineer in scene 2 never saw it. |
| 7 | 1:45–2:00 | — | Title card | Voice-over: "Sutra runs on Gemini Live, with an ADK agent deployed on Vertex AI Agent Engine. Jira, staging and mail are mock services, so every action is safe to replay. Barge-in stops the voice in about 80 milliseconds." | Only measured numbers. Gemini Enterprise is not mentioned. |

**If short of time:** drop scene 4 first, then scene 3. Keep scenes 2, 5 and 6: they show the grounded voice answer with the confirmation gate, honesty about what can't be verified, and role-based access.

## Numbers you may say

- **Barge-in:** about **80 ms** from speech to stopped playback (80 ms and 79 ms on two 13 Dec mic runs; 5 Dec rehearsal similar).
- **Time to first audio:** the badges across the 13 Dec mic runs ranged from 0.1 to 4.8 s (the first, cold turn is the slowest), and the 5 Dec rehearsal median was 1.7 s. Say "about 1 to 2 seconds" or quote the badge on screen. Never "sub-second".
- **Drift rules baseline:** F1 0.35 on 42 real OpenBao PRs. Only quote it if you also say it's the rules baseline.

## Before recording

- Restart `start-rehearsal.ps1` and reseed, so the mocks start empty and the receipt reads STG-1001 and the RFE reads RFE-1001.
- Ask one throwaway question first (not recorded), so scene 2 isn't the cold first turn. In scene 2, cut in as soon as Sutra starts answering.
- Run the scenes in the order above in one session. Scene 6 switches the role, which opens a new Live session (2 of the 4 allowed).
- Known variance:
  - Sutra sometimes repeats a read-back once (case 8 on the mic run).
  - Re-take a scene if either happens on camera.
