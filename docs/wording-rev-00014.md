# Wording changes for rev 00014 (for approval)

Rules applied everywhere:

- Say it once. Cut repeats such as "instead of guessing" and "nothing changes" where the same screen already says it.
- Short sentences. No em dashes, no "Done!", no "Please clearly", no "pre-scoped", "live KB", "Proof:" or "execute ho gaya".
- Name the real thing ("FinBank", "v3.9", "the brief") instead of "the action", "the combination" or "the requested action".
- Spoken replies stay Hinglish, so they match the Gemini Live voice.

New content: Sutra now says **why** it can't verify CockroachDB 24. It says so in the Try these panel, in its spoken reply (both engines) and in the video caption.

---

## 1. Try these panel (voice page, right side)

| Where | Now | Proposed |
|---|---|---|
| Subheading | Say the line, or tap it to send it as text. | Say each line, or tap it. |
| Step 1, result | Sutra says yes: MD5 over TLS works on FinBank's v3.8, and lists its sources. | Yes: MD5 over TLS works on FinBank's v3.8. The sources are listed under the answer. |
| Step 2, title | Interrupt and correct it | Cut in and correct it |
| Step 2, result | Sutra stops mid-sentence and re-checks. SCRAM needs connector v3.9, FinBank runs v3.8, and it offers to stage the upgrade. | Sutra stops and checks again. SCRAM needs connector v3.9 and FinBank runs v3.8, so it offers the upgrade and shows the client brief. You can edit the brief before saying yes. |
| Step 3, title | Say yes to the action | Say yes |
| Step 3, result | v3.9 is staged on FinBank's staging system and a client brief is emailed. A link to the brief appears. | v3.9 goes onto FinBank's staging system and the brief is emailed. A link to it appears. |
| Step 3, "no" link | Or say "Nahi" (no): nothing is staged or sent. | Or say "Nahi" (no). Nothing is staged or sent. |
| Step 4, title | Ask something it can't verify | Ask about something unverified |
| **Step 4, result** | Sutra says it can't confirm this instead of guessing, and offers to raise it with the code owner. | **No connector code, release note or approved field note covers Kerberos FIPS rotation on CockroachDB 24, so Sutra won't say yes or no. It names the code owner and offers to file an RFE.** |
| Step 5, title | Teach it a fix from the field | Save a field note |
| Step 5, result | Saved for review. A security lead approves it under What Sutra knows. | It waits for a security lead to approve it under What Sutra knows. Until then Sutra doesn't use it. |
| Footer | Then switch Viewing as to Core developer and ask again: answers now include the source file and line. | Then switch Viewing as to Core developer and ask again. The answer now shows the source file and line. |

Unchanged: heading "Try these, in order", the lines to say, and their meanings.

## 2. What Sutra says when it can't verify (spoken)

| Engine | Now | Proposed |
|---|---|---|
| Text engine | Yeh combination abhi verified nahi hai — main guess nahi karunga. Owner {owner} ko RFE route karun? | CockroachDB 24 par kerberos_fips ke liye na code mein kuch hai, na release notes mein, isliye confirm nahi kar sakta. {owner} ko RFE file karun? |
| Text engine (Devanagari) | यह combination अभी verified नहीं है — मैं अंदाज़ा नहीं लगाऊँगा। क्या owner {owner} को RFE भेजूँ? | CockroachDB 24 पर kerberos_fips के लिए न code में कुछ है, न release notes में, इसलिए confirm नहीं कर सकता। {owner} को RFE file करूँ? |
| Gemini Live (prompt rule 2) | If capability_lookup returns status "unverified", say it is not verified, call find_code_owner, and offer to file a pre-scoped RFE via propose_action. | If capability_lookup returns status "unverified", say in one short sentence that nothing in the code, release notes or approved field notes covers it, so you can't confirm it. Then call find_code_owner and offer an RFE via propose_action, e.g. "CockroachDB 24 par kerberos_fips ka na code hai na release note, isliye confirm nahi kar sakta. Code owner ko RFE file karun?" |
| RFE card heading (text engine) | CockroachDB 24 ke liye pre-scoped RFE {owner} ko file karun? | CockroachDB 24 ke liye {owner} ko RFE file karun? |

(The product and auth mode are filled in from the question; CockroachDB 24 / kerberos_fips is the demo case.)

## 3. Other spoken replies (text engine; the Devanagari versions get the same edits)

| Key | Now | Proposed |
|---|---|---|
| supported | Haan, {product} {auth} {tenant} ke {version} par supported hai. Proof: {proof}. | Haan, {tenant} ke {version} par {product} {auth} chalega. Source: {proof}. |
| needs_upgrade | Pack {min_ver} se supported hai, par {tenant} {installed} pe hai — abhi rotation fail hoga. {tenant}-Staging par {connector} {target} stage karke brief email karun? | Yeh {min_ver} se chalta hai, aur {tenant} abhi {installed} par hai, toh rotation fail hoga. {tenant}-Staging par {target} stage karke brief bhej dun? |
| done_brief | Done! Verified compatibility brief ({brief_id}) email kar diya aur staging update ho gaya. | Ho gaya. Staging par {target} lag gaya aur brief {brief_id} email kar diya. |
| done_generic | Done! Requested action execute ho gaya. | Ho gaya. |
| cancelled | Theek hai, action cancel kar diya gaya hai. Koi update stage ya email nahi kiya. | Theek hai, cancel kar diya. Kuch stage ya email nahi hua. |
| reprompt | Please clearly 'Haan' ya 'Nahi' bolein confirm karne ke liye. | Samjha nahi. Haan ya nahi? |
| confirm_failed | Confirmation failed ({code}). Please ask again. | Yeh confirm nahi ho paya. Ek baar phir boliye. |
| brief_on_hold | Brief abhi edit ho raha hai. Screen par Save kijiye, phir "Haan" boliye. | Brief abhi edit ho raha hai. Pehle Save kijiye, phir Haan boliye. |
| field_note_saved | Field note review queue mein save ho gaya ({review_id}). Security lead sign-off ke baad live KB update hoga. | Note save ho gaya. Security lead approve karenge, tab se main ise use karunga. |
| ambiguous_product | Aapne {products} bola — main guess nahi karunga. Kis product ke liye check karun? | Aapne {products} dono bola. Kaunsa check karun? |
| Upgrade card heading | Stage {connector} {version} on {tenant}-Staging + email compatibility brief? | {tenant}-Staging par {connector} {version} stage karke brief bhej dun? |

## 4. Approval card

| Where | Now | Proposed |
|---|---|---|
| Label | Waiting for your go-ahead | Waiting for your yes |
| Label while editing | Editing the client brief: on hold | Editing the brief. Nothing is sent while you edit. |
| Hint | Nothing happens until you say "Haan" (yes). Say "Nahi" (no) or interrupt to cancel. | Say "Haan" (yes) to go ahead, or "Nahi" (no) to cancel. |
| Hint while editing | Nothing is sent while you edit. Saving asks you to approve the new version. | After you save, Sutra asks for a yes again. |

Unchanged: "Yes, send it (Haan)", "Yes, do it (Haan)", "No (Nahi)", "Edit", "Save changes", "Discard edits", "Add a point", "Client brief", "Sources".

## 5. Messages in the conversation

| When | Now | Proposed |
|---|---|---|
| Brief saved | Brief updated. Check it, then say "Haan" to send. | Brief updated. Say "Haan" to send it. |
| Brief saved, paths removed | Brief updated. Source paths were removed from your edit. Check it, then say "Haan" to send. | Brief updated. File paths were removed from your edit. Say "Haan" to send it. |
| Edit too late | That brief can no longer be edited, so nothing was sent. Ask Sutra again. | This brief can't be edited any more. Nothing was sent; ask again. |
| Brief sent | Upgrade staged and client brief emailed (BRF-1001). | Upgrade staged and brief emailed (BRF-1001). |
| RFE filed | Done. Action carried out (RFE-1234). | RFE filed (RFE-1234). |
| Other action done | Done. Action carried out. | Done. |
| Cut in on a pending action | You interrupted, so the pending action was cancelled. Nothing was changed. | You cut in, so the pending action was dropped. Nothing changed. |
| Cancelled | Cancelled. Nothing was changed. | Cancelled. Nothing changed. |
| No live voice | Live voice is unavailable right now, so Sutra is answering in text only. | Live voice isn't available right now. Sutra will answer in text. |
| No mic | The microphone isn't available in this browser. Type instead, or tap a line under Try these. | This browser can't use the mic. Type, or tap a line under Try these. |

## 6. Voice page

| Where | Now | Proposed |
|---|---|---|
| Status while speaking | Sutra is speaking. Tap Stop, or just talk, to interrupt. | Sutra is speaking. Talk or tap Stop to cut in. |
| Status while thinking | Sutra is checking the code, release notes and this customer's setup… | Checking the code and FinBank's setup… (uses the selected customer's name) |
| Empty conversation | Ask about FinBank's setup, for example "Will password rotation work on PostgreSQL 16?", or start with step 1 of Try these. | Start with line 1 under Try these, or ask your own question about FinBank. |

Unchanged: "Listening. Speak in Hindi, English or a mix.", "Tap the mic to talk, or type a question.", "Or type a question…", "On a call with", "Stop".

## 7. Landing page

| Where | Now | Proposed |
|---|---|---|
| Headline | Ask what the product really supports, and get an answer from the code | Ask what the product supports. Get the answer from the code. |
| Intro | Docs fall behind releases. When a support or field engineer is on a customer call, they can't read the source, so they escalate and wait. Sutra answers by voice instead, from the code itself. | Docs fall behind releases. Engineers on customer calls can't read the source, so they escalate and wait. Sutra answers by voice, from the code. |
| Scenario | …They run PostgreSQL 16 and want to know if automatic password rotation will work. | …They run PostgreSQL 16 and ask if password rotation will work. |
| Help line | The next screen walks you through it step by step. A microphone helps but isn't required; every step can be tapped. | The next screen has the lines to say. No mic? Tap each line instead. |
| Card 1 | Ask out loud / In Hindi, English or a mix of both. Interrupt whenever you like, just as you would a colleague. | Ask out loud / In Hindi, English or a mix. Cut in any time. |
| Card 2 | Get an answer with sources / Sutra checks the source code, release notes, open Jira caveats and what this customer has deployed, then cites where the answer came from. | Answers come with sources / Sutra checks the code, release notes, open Jira tickets and the customer's installed version, and lists what it used. |
| Card 3 | Nothing changes until you say yes / When Sutra wants to stage a fix or email a brief, it reads the action back and waits for "Haan" (yes). | Nothing happens until you say yes / Before it stages an upgrade or emails a customer, Sutra reads the action back and waits for a yes. |
| Footer | Prototype. Source files, line numbers and code owners come from the real openbao/openbao repository. FinBank and the other customers, their connector versions, the Jira tickets, the staging portal and the mailer are made up for the demo, so nothing you do here reaches a real system. | Prototype. Source files, line numbers and code owners are real, from openbao/openbao. The customers, their versions, the Jira tickets, the staging system and the mailer are made up, so nothing here reaches a real system. |

Unchanged: "Try it · about 2 minutes", "Start the call", "See what Sutra knows".

## 8. Role hints (under "Viewing as")

| Role | Now | Proposed |
|---|---|---|
| L2 support | Also sees a summary of docs that disagree with the code. | Also sees where the docs disagree with the code. |
| Core developer | Also sees source file and line, and can fix drifted docs. | Also sees the source file and line, and can fix the docs. |
| Security lead | Full view. Approves field notes into the knowledge base. | Sees everything. Approves field notes. |

Unchanged: support, field and partner roles ("Answers cite release notes. Source code stays hidden.").

## 9. What Sutra knows (console)

| Where | Now | Proposed |
|---|---|---|
| Intro | Everything Sutra answers from: what each connector version supports, docs that have drifted from the code, and field notes waiting for sign-off. What you see depends on who you're viewing as. | What Sutra answers from: what each connector version supports, where the docs disagree with the code, and field notes waiting for approval. What you see depends on your role. |
| Drift, subheading | Checked automatically on every merged pull request to openbao/openbao. | Checked on every merged openbao/openbao pull request. |
| Drift, hidden | Hidden for your role. L2 support, core developers and security leads can see drift alerts; switch Viewing as to try it. | Hidden for your role. Switch Viewing as to L2 support, Core developer or Security lead to see these. |
| Replay, description | {n} merged openbao/openbao PRs, each labelled by a person from the git history. Sutra runs its drift check on the stored diff. Read-only: nothing is posted to GitHub. | {n} real merged openbao/openbao PRs, each labelled by a person from the git history. Sutra checks the saved diff. Nothing is posted to GitHub. |
| Replay, label | Reviewer's label: | Human label: |
| Verdict, clean | Sutra correctly found no drift | No drift, and Sutra agrees |
| Verdict, false alarm | False alarm: Sutra flagged drift the reviewer didn't | False alarm: Sutra flagged drift the label doesn't |
| Matrix footer | Source file paths are hidden for your role; you get release manifest proof only. | File paths are hidden for your role. You see release notes only. |
| Review queue | Field notes and code changes are not trusted until a security lead approves them. | Sutra won't use field notes or PR changes until a security lead approves them. |
| After approving | Approved {id}; it is now promoted to live KB and Sutra will use it. | Approved. Sutra uses this from now on. |
| Webhook button | Send a sample webhook (made-up diff) | Test with a made-up PR |
| Webhook result | Checked sample PR #N (made-up diff) against openbao/openbao. Nothing was sent to GitHub. | Checked made-up PR #N against openbao/openbao. Nothing was sent to GitHub. |
| Repo locked | Only core developers and security leads can re-sync the repository or send webhooks. | Only core developers and security leads can re-sync or test webhooks. |

Unchanged: panel titles, "Sutra caught it", "Sutra missed it", "Fix the doc", "Ignore", "Re-sync", the pinned-repo note, the usage stats.

## 10. Brief page

| Where | Now | Proposed |
|---|---|---|
| Label | Client compatibility brief · as emailed | Client brief, as emailed |
| Check line | Checked for leaks: contains no source code or internal file paths | No source code or internal file paths |

## 11. Video captions (demo runner, shown on the recording)

| Step | Now | Proposed |
|---|---|---|
| 1 | Docs lag the code. Engineers on customer calls can't read the source, so they escalate. | Docs lag the code. On a customer call, engineers can't read the source, so they escalate. |
| 2 Ask | A support engineer on a call with FinBank asks, in Hinglish, if rotation will work. | A support engineer on a FinBank call asks, in Hinglish, if rotation will work. |
| 3 Check | SCRAM needs connector v3.9; FinBank runs v3.8. The card shows exactly what the client gets. | SCRAM needs v3.9 and FinBank runs v3.8. The card shows the email before it's sent. |
| 3 Done | v3.9 staged on FinBank's staging system; the edited brief is sent, with no source code in it. | v3.9 staged. The edited brief is emailed, with no source code in it. |
| 4 Ask | Ask about a combination nobody has verified. | Ask about something with no evidence either way. |
| **4 Result** | Sutra says it can't confirm this, and offers an RFE to the code owner instead of guessing. | **No code or release note covers this, so Sutra won't guess. It offers an RFE to the code owner.** |
| 5 | Now as a core developer: developers also see the exact source file and line. | Same question as a core developer, now with the source file and line. |
| 6 Caught | Sutra flags the drift, matching the human label. A developer can fix the doc from here. | Sutra flags it, matching the human label. A developer can fix the doc here. |
| End | Sutra: answers from the code, by voice, in the team's language, and nothing changes until you say yes. | Sutra answers from the code, by voice, in Hinglish. Nothing changes until you say yes. |

Unchanged: "Cut in mid-answer and correct it.", "Nothing happens until the engineer says yes.", "Real openbao/openbao file and line numbers. Support engineers never see these.", the #1923 caption.
