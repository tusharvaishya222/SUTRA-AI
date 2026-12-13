# Handoff: video rehearsal flow (13 Dec 2026)

## Where things stand

- **Validation done.** 10 functional support asks on Gemini Live against the real `openbao/openbao` checkout. Typed run 10/10, mic run 9/10; the one miss was case 1's cold first turn, not barge-in (79–80 ms measured). Details: [09-LIVE-MIC-10-CASES.md](09-LIVE-MIC-10-CASES.md).
- **Live.** `sutra-live` serves main at `a757d62` (PR #4 plus the seed export, LICENSE and NOTICE) on revision `sutra-live-00023-rws`. Traffic had been pinned to `sutra-live-00022-tev` (a 6 Dec build), so earlier deploys took no traffic; it now follows the latest revision. To undo: `gcloud run services update-traffic sutra-live --to-revisions sutra-live-00022-tev=100 --region us-central1 --project bwgemini-516403`.
- **Video flow rebuilt** on [10-DEMO-VIDEO-2MIN-DRAFT.md](10-DEMO-VIDEO-2MIN-DRAFT.md) in `tests/demo/sutra.demo.spec.ts`. The typed check against `sutra-live` passed (1 passed, 151 s of runner time, scene 3 declined on the first try). The `-Rehearse` run with the phone has not been done.

## What the rebuilt flow does

| Scene | Time | Content |
| :- | :- | :- |
| 1 | 0:00–0:08 | Hook voice-over on the landing page, mic off. |
| 2 | 0:08–0:40 | Case 1, FinBank Postgres 16 SCRAM. Then the cut-in "Ruko, bas itna batao…", then "Theek hai, FinBank staging pe upgrade daal do.". Then, if the card is a brief, one edit to the English brief (" Cutover planned for Friday."), then "Haan, kar do.". Done when the system line says "Upgrade staged and brief emailed" or "Done." |
| 3 | 0:40–0:55 | Case 3, Oracle pluggable DBs. Sutra usually shows the card with its answer, so the next line is "Nahi, pehle customer se baat karta hoon." If no card appears: "…proposal do.", and only with still no card pending, "Oracle connector v3.9 FinBank staging pe stage karo." (said while a card is up, it counts as a yes and stages it). Expects "Cancelled. Nothing changed." |
| 4 | 0:55–1:05 | Case 6, AcmeBank InfluxDB tokens: a plain yes on v3.9. |
| 5 | 1:05–1:25 | Case 8, MongoDB 7: unverified, RFE card, then "Haan, code owner ko request bhej do." Expects "RFE filed (…)". |
| 6 | 1:25–1:45 | Role switch to `core_dev` on `/voice`, then case 10. Expects `dev-provenance` with `.go:<line>`. |
| 7 | 1:45–2:00 | Agent Engine proof cue (only with `-AgentEngineProof`), then the closing voice-over. |

**Other behaviour:**
- Before recording, the flow types one throwaway question ("IndusPay ke paas kaunsa pg-connector hai?") on a warm-up `/voice` page, then returns to the landing page.
- Each scene has a plain-words retry line if a card doesn't appear, the same retries as `tests/demo/sutra.live10.spec.ts`.
- **Removed:** the old CockroachDB "kerberos_fips" scene, the brief-page visit, and the `/console` real-PR drift replay. Doc 10 dropped them.
- **Barge-in note:** the existing `turn()` clicks the barge-in button just before a cut-in line in phone-prompter modes, so the line is heard clearly. So the on-screen "Stopped in X ms" badge measures the button, not speech. The 80 ms figure in the closing voice-over comes from the mic runs.

## Next steps

1. **Rehearse with the phone** when the user starts it (it runs `adb reverse`, so only on the user's word):
   ```
   $env:GOOGLE_CLOUD_PROJECT = "bwgemini-516403"; powershell -ExecutionPolicy Bypass -File D:\Sutra\SUTRA-AI\scripts\record-demo.ps1 -Rehearse -Windowed
   ```
2. **Length:** typed runner time is 151 s against a 2-minute target. Check the spoken timing on the rehearsal before trimming anything.
3. **Record:** the same command without `-Rehearse` (add `-ManualRecord` to press Win+Alt+R yourself).

## Rules still in force

- Never write to the real `openbao/openbao`. RFEs and briefs go only to the mock services.
- `sutra-live` redeploys are authorized, through `infra/scripts/deploy-live.ps1` only. Commits and pushes happen only when the user asks.
- No secrets or live URL in any file. Look the URL up with `gcloud run services describe sutra-live --region us-central1 --project bwgemini-516403 --format "value(status.url)"`.
- Don't use adb or start the flow unless the user says so.
- Leave `SutraPrototypeSubmissionBWG.pdf` and `.pptx` alone. They're the user's untracked files. `.gcloudignore` doesn't cover `*.pptx`; the last deploy added it temporarily and then restored the file.
- Live mic runs are runner-driven: the user only speaks from the phone prompter.

## Running processes

- None. The local rehearsal stack stopped at 15:10 on 13 Dec; the video flow uses `sutra-live`.
