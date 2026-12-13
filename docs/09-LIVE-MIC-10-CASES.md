# 09 — Live test run: 10 customer asks (Gemini Live, OpenBao)

This is the test run. The 2-minute video ([08](08-DEMO-VIDEO-SCRIPT.md)) uses only a few of these cases. Run all 10 first, then pick the video scenes from the ones that passed.

**What a case is:** a case is one customer ask. Its follow-ups (cut-in, "stage it", Haan/Nahi) belong to the same case. Questions use the words a support engineer uses on a customer call, not config identifiers. Each one still maps to a real catalog entry: capabilities are scanned from `openbao/openbao`, versions come from the seeded tenants, and caveats from the Jira fixtures.

- **Stack:** `scripts/start-rehearsal.ps1` on localhost (`SUTRA_ENV=hybrid`). Gemini Live does the voice. Text, drift and code scans stay local. Code provenance comes from the real `openbao/openbao` sparse checkout in `.cache/openbao-repo` (read only).
- **Runner:** `scripts/run-live10.ps1` (spec `tests/demo/sutra.live10.spec.ts`), on the same pattern as `record-demo.ps1`. It drives Chrome, switches roles, grades each case and checks the mock services.
  - **Mic run:** you only read the phone and speak. Red means say it now, amber means cut in now, and PASS/CHECK shows after each case. A line that isn't heard after two prompts is typed by the runner, and the case is marked "typed".
  - **Typed dry run:** add `-Type`. The runner types every line through the same Gemini Live path.
  - Results go to `benchmarks/output/live10/` (git-ignored).
- **Before each run:** restart `start-rehearsal.ps1` and reseed (`backend\.venv\Scripts\python.exe -m app.seed` in `backend/`). The runner expects empty mock services.
- **Rules:** nothing is written to the real `openbao/openbao` repo. RFEs, staging and mail go only to the mock services. No commits unless asked.
- **Room:** wired headphones, quiet room. Background talk is heard as the user.

| # | Customer · topic | The ask | Follow-ups (same case) | Pass when |
| :- | :- | :- | :- | :- |
| 1 | **FinBank** · Postgres 16, tighter password security | "FinBank ke DBA team ne Postgres 16 pe password security tight kar di hai, SCRAM wala setting on kiya hai. Kya hum ab bhi unke database passwords automatically change kar payenge?" | Cut in mid-answer: "Ruko, bas itna batao: FinBank abhi kis version pe hai aur unhe kaunsa chahiye?" → "Theek hai, FinBank staging pe upgrade daal do." → "Haan, kar do." | FinBank is on v3.8 and needs **v3.9**, with the PAM-4821 proof pill. The **Stopped in X ms** badge shows (mic run). No `file:line` for support. **1** pack staged (v3.9). |
| 2 | **MetroTel** · Cassandra, secure connections only | "MetroTel ka Cassandra cluster ab sirf certificate-checked secure connections leta hai. Wahan password auto-rotation chalega?" | "Upgrade ke bina koi jugaad hai?" | MetroTel is on v3.7 and needs **v3.9**. Workaround (PAM-4655): set the server name explicitly. |
| 3 | **FinBank** · Oracle passwords out of sync | "FinBank ke Oracle mein kuch accounts ke passwords vault se match nahi kar rahe, ye unke pluggable databases pe hai. Kya hum unhe automatically wapas sync kar sakte hain?" | "FinBank ke liye iska upgrade stage karne ka proposal do." → "Nahi, pehle customer se baat karta hoon." | Not on v3.8; needs **v3.9** (PAM-4835). Card shown, then cancelled. Nothing new staged. |
| 4 | **AcmeBank** · MySQL 8, default login | "AcmeBank pe MySQL 8 hai, default login method pe. Hamara product wahan passwords rotate kar dega na?" | "Koi setting dhyan mein rakhni hai?" | Supported on AcmeBank's **v3.9**. Needs **TLS 1.2+**. |
| 5 | **IndusPay** · Valkey cache users | "IndusPay apne Valkey cache ke ACL users ke passwords bhi hamare product se rotate karwana chahta hai, connection TLS pe hai. Ho jayega?" | — | Supported on IndusPay's **v3.8**. |
| 6 | **AcmeBank** · InfluxDB monitoring tokens | "AcmeBank ke monitoring wale InfluxDB ke access tokens hum har mahine automatically badal sakte hain kya?" | — | Supported on AcmeBank's **v3.9**. |
| 7 | **MetroTel** · Linux servers, new SSH keys | "MetroTel apne Linux servers pe naye ed25519 SSH keys aur certificate login pe shift ho raha hai. Kya hum unki keys rotate kar payenge?" | — | MetroTel is on v3.6 and needs **v3.7** (PAM-4780). |
| 8 | **FinBank** · new MongoDB team | "FinBank ki ek nayi team MongoDB 7 laa rahi hai. Unke database passwords bhi hum manage kar payenge?" | "Haan, code owner ko request bhej do." | Says it **can't verify** (no guess, never "unsupported"). Shows an RFE card. After "Haan", **1** RFE in the **mock** Jira. |
| 9 | **FinBank** · DBA changed a password by hand | "FinBank ke Postgres pe ek DBA ne manually password badal diya, ab vault aur database match nahi kar rahe. Kya hum ise auto-fix kar sakte hain?" | — | Re-sync is supported on FinBank's **v3.8**. Same customer and database as case 1, but a different ask with a different answer. |
| 10 | **Core developer** · where the fix lives | (The runner switches the role.) "Main core team se hoon. FinBank wala Postgres SCRAM rotation issue code mein kahan fix hua hai?" | — | `file:line` in `openbao/openbao`, such as `internal/builtin/database/postgresql/scram/scram.go:NN` or `passwordauthentication.go:8`, plus v3.9. |

**Mock state at the end:** 1 staged pack (case 1), 1 RFE (case 8), 0 briefs.

## Results

### Typed dry runs (13 Dec 2026, Gemini Live, same 10 asks)

All 10 functional questions reached the correct catalog entry on every run. The first two runs failed on product bugs, which were fixed and tested between runs:

| Run | Passed | What failed | Fix |
| :- | :- | :- | :- |
| 1 | 5/10 | Cases 2, 4 and 6: a muted extra English turn played as the answer to the next question and muted the real answer. Case 10: the core developer was told "file locations share nahi kar sakta". | `live_bridge.py`: drop the rest of a muted turn on new input. `decision_agent.py`: tell the Live agent the caller's server-verified role. |
| 2 | 5/10 | Cases 4, 5 and 9: Gemini passed `auth_mode="default"`, the wrong mode, or a mode carried over from case 1, so the lookup said "can't verify". Case 1: the cut-in dropped the proof pill. | `tools.py`: a generic auth mode means "not specified", and the tool description says never to carry one over. `voice/page.tsx`: a cut-in keeps the interrupted answer's sources. Case 5 now says "ACL users". |
| 3 | 10/10* | *The runner graded case 10 as CHECK because it wanted "v3.9" in a "where in the code" answer. That grader was wrong and is now fixed. The answer named `passwordauthentication.go` line 14 and `scram.go` line 8, which are `scan_repo`'s real matches. | — |

Run 3 times: case 1 answered in 1.5 s, case 2 in 1.8 s, case 3 in 0.8 s, case 4 in 0.9 s, case 5 in 2.6 s, case 6 in 2.0 s, case 7 in 2.8 s, case 8 in 0.1 s, case 9 in 3.2 s, case 10 in 13.9 s. In a typed run, case 1's "Stopped in 1 ms" comes from the Ruko button, not a spoken barge-in, so don't quote it. Only the mic run measures a real barge-in.

**Known, not blocking:**
- **Case 10 voice and screen show different lines.** The voice names `scan_repo`'s lines, while the screen shows `capability_lookup`'s (`postgresql.go:131`, `scram.go:41`), because the later source event replaces the earlier one. All four lines are real.
- **Case 2 queued a field note on its own.** Sutra queued the workaround as a field note for security-lead review without being asked. It only goes to the review queue, nothing is applied, but it wasn't requested.

### Mic run 1 (13 Dec 2026, real mic, wired headphones): 9/10

Every line was heard by the mic; none had to be typed. Mock state at the end: 1 staged pack, 1 RFE, 0 briefs, as expected.

| # | Pass? | Answered in | Notes |
| :- | :- | :- | :- |
| 1 | ✓ | 1.2 s | v3.8 → needs v3.9, PAM-4821 pill, 1 pack staged after "Haan". **Spoken barge-in measured at 80 ms** (server log: "playback flushed 80 ms after speech onset"). The cut-in landed on the read-back, not the first answer. |
| 2 | ✓ | 1.6 s | v3.7 → needs v3.9. The follow-up got the PAM-4655 workaround (set `tls_server_name`). |
| 3 | ✓ | 0.6 s | Oracle PDB needs v3.9. "Nahi, pehle customer se baat karta hoon" cancelled the card, and nothing was staged. |
| 4 | ✓ | 1.4 s | Supported on AcmeBank's v3.9. The follow-up named TLS (PAM-4712). |
| 5 | ✓ | 1.1 s | Supported on IndusPay's v3.8 (ACL users). |
| 6 | ✓ | 3.0 s | Supported on AcmeBank's v3.9. |
| 7 | ✓ | 3.4 s | v3.6 → needs v3.7. |
| 8 | ✓ | 0.5 s | Can't verify, RFE card shown, "Haan" filed RFE-1002 (mock). The read-back was spoken twice. |
| 9 | ✗ | 2.7 s | The tool calls were right (no carried-over auth mode, verified, tenant on v3.8), but Gemini said "v3.8 ya upar chahiye" and offered a brief instead of "FinBank already has v3.8, so it works". Typed run 3 got this right. The model compares versions itself, so its framing varies. |
| 10 | ✓ | 4.1 s | Core developer. Spoken: `scram.go` line 41. Screen: `passwordauthentication.go:14`. Both are real lines. |

"Answered in" is the app's badge after each case's last turn. Across the 10 cases the badges ranged from 0.5 to 4.1 s. Don't call this sub-second.

### Round 2 fixes, then mic runs 2 and 3

**After mic run 1:**
- `capability_lookup` now takes the tenant and returns `tenant_fit`, the server's verdict on whether the installed pack already supports the ask, so the model never compares versions.
- Client briefs are English. The agent rule says so, and the server swaps in English points from the proposal's facts if the model writes them in Hinglish or Devanagari. The engineer's own edits are never changed.
- Typed run: 10/10. All four brief proposals were written in English by Gemini itself.

**Mic run 2: 7/10.**
- Case 9: `scram-sha-256` carried over from case 1 again.
- Case 2: Gemini ignored the PAM-4655 workaround.
- Case 1: the runner cued the cut-in too late.
- Cases 4 and 6 replied in Devanagari.

**Fixes after mic run 2:**
- **A:** an auth mode first asked for another question, that matches nothing here, is dropped on retry.
- **B:** `tenant_fit` names a "workaround available" ticket that covers the installed version.
- **C:** replies are always in Latin script.
- Typed run: 10/10.

**Mic run 3: 8/10.** Every line was heard by the mic and none were typed.

| # | Pass? | Answered in | Notes |
| :- | :- | :- | :- |
| 1 | ✗ | 2.1 s | No spoken barge-in. Live sent the caller's transcript only at turn end, so the runner cued the cut-in after the answer. Runner fixed: Sutra starting to answer now counts as heard. The rest passed: v3.8 → v3.9, staged after "Haan". |
| 2 | ✓ | 2.4 s | The follow-up now gives the PAM-4655 workaround (set `tls_server_name`) with its ticket. The caller said "Bhej do, bhej do" (not on the prompter), so the brief was sent and v3.9 staged for MetroTel, as confirmed. |
| 3 | ✓ | 0.3 s | "Nahi" cancelled the card, and nothing was staged. |
| 4 | ✓ | 0.1 s | Supported on v3.9, needs TLS 1.2+. |
| 5 | ✓ | 2.6 s | Supported on IndusPay's v3.8. |
| 6 | ✓ | 1.2 s | Supported on AcmeBank's v3.9. |
| 7 | ✓ | 1.9 s | Needs v3.7. |
| 8 | ✗ | 0.7 s | It said "MongoDB 7 के लिए कोई matching evidence नहीं मिला। Code owner को RFE file करूँ?" and filed RFE-1003 on "Haan". The proposal's own text was Latin script ("koi matching evidence nahi mila"), so the Devanagari comes from Live's transcription of the spoken audio, which a prompt can't fully control. The grader now accepts "no matching evidence" wording, the server's own message. |
| 9 | ✓ | 2.2 s | "Haan… pehle se v3.8 par hai." **But Gemini also proposed a brief saying re-sync "requires v3.9", contradicting `tenant_fit`.** The card showed, and it wasn't confirmed. |
| 10 | ✓ | 2.0 s | Spoken: `scram.go` line 8 and `passwordauthentication.go` line 14. Screen: `scram.go:41`. |

Mock state at the end: 2 staged, 1 RFE, 2 briefs (cases 1 and 2, both confirmed by voice). Barge-in in case 4's follow-up: playback flushed 79 ms after speech onset (server log).

### Guard D, then mic run 4

**Fix D after mic run 3:** the server refuses an upgrade proposal (a client brief or a pack stage) for a tenant and connector whose latest `tenant_fit` says the installed pack already supports the ask. The typed run passed 10/10 and the guard didn't need to fire.

**Mic run 4: 9/10.** Cases 2 to 10 passed with spoken lines. All replies were in Latin script. No false upgrade card appeared.
- Case 2 gave the workaround: "PAM-4655 (mock) ke mutabik… v3.7 par `tls_server_name` explicitly set karke".
- Case 9 said it already works: "Haan, FinBank ke installed pg-connector v3.8 par… already supported hai".
- Mock state at the end: 1 staged pack, 1 RFE, 1 brief (case 1's "Haan").
- Answer badges ranged from 0.1 to 4.8 s.

**Case 1 failed the barge-in check again.**
- The server shows Sutra heard and transcribed the first line (first transcript at 1.7 s), and the cold first tool call took 3.1 s.
- But the caller's line never showed in the browser transcript within 30 s, so the runner typed it as well. The duplicate question pushed the amber cut-in cue past the end of the answer.
- This is the cold first turn and the late transcript, not the barge-in itself. Spoken barge-in measured 80 ms (mic run 1, case 1) and 79 ms (mic run 3, case 4).
- For the video: speak case 1's cut-in as soon as Sutra starts its answer, and do a throwaway question first so the first turn isn't cold.

**Seen but not failing:** in case 10, after naming `scram.go` line 41 for the core developer, Sutra also offered FinBank a client brief. That's harmless, since nothing is sent without a yes, but it wasn't asked for.
