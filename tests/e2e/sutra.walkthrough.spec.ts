/**
 * Narrated, slow-motion walkthrough of the Sutra prototype.
 *
 * Every case and step is written onto the page in a caption panel, so a human can
 * follow along in the headed browser (or in the recorded video).
 *
 * - "CORE" cases validate the claims made in the Build with Gemini idea deck and the
 *   reviewer feedback (FB-01..FB-04). They use hard assertions.
 * - "PROBE" cases test inputs a real field engineer would say. They never fail
 *   the run; each one is recorded as PASS or GAP on screen and in walkthrough-results.json.
 */
import { expect, test, type Page, type APIRequestContext } from "@playwright/test";
import * as fs from "node:fs";
import * as path from "node:path";

const MOCK_URL = process.env.E2E_MOCK_URL ?? "http://127.0.0.1:8010";
const DWELL = Number(process.env.SUTRA_WALK_DWELL_MS ?? 2200);
const TYPE_DELAY = Number(process.env.SUTRA_WALK_TYPE_DELAY_MS ?? 45);

type Verdict = "PASS" | "GAP" | "FAIL" | "INFO";
type Row = { id: string; title: string; verdict: Verdict; detail: string };
const scoreboard: Row[] = [];

let page: Page;

// ---------- on-screen caption panel ----------

async function renderPanel(
  p: Page,
  caseId: string,
  caseTitle: string,
  step: string,
  tone: "run" | "ok" | "gap" | "fail" = "run",
) {
  const rows = scoreboard.slice(-14);
  await p.evaluate(
    ({ caseId, caseTitle, step, tone, rows }) => {
      let el = document.getElementById("sutra-walk-caption");
      if (!el) {
        el = document.createElement("div");
        el.id = "sutra-walk-caption";
        document.body.appendChild(el);
      }
      const toneColor: Record<string, string> = {
        run: "#38bdf8",
        ok: "#34d399",
        gap: "#fbbf24",
        fail: "#f87171",
      };
      const verdictColor: Record<string, string> = {
        PASS: "#34d399",
        GAP: "#fbbf24",
        FAIL: "#f87171",
        INFO: "#94a3b8",
      };
      el.setAttribute(
        "style",
        [
          "position:fixed",
          "top:12px",
          "right:12px",
          "width:400px",
          "max-height:calc(100vh - 24px)",
          "overflow:hidden",
          "z-index:2147483647",
          "pointer-events:none",
          "background:rgba(2,6,23,0.94)",
          `border:2px solid ${toneColor[tone]}`,
          "border-radius:14px",
          "padding:14px 16px",
          "font:13px/1.45 ui-sans-serif,system-ui,Segoe UI,sans-serif",
          "color:#e2e8f0",
          "box-shadow:0 10px 30px rgba(0,0,0,.5)",
        ].join(";"),
      );
      const esc = (s: string) =>
        s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c] as string);
      el.innerHTML = `
        <div style="font-size:11px;letter-spacing:.08em;color:#94a3b8">SUTRA WALKTHROUGH · ${esc(caseId)}</div>
        <div style="font-size:16px;font-weight:700;margin:2px 0 8px;color:#fff">${esc(caseTitle)}</div>
        <div style="font-size:14px;color:${toneColor[tone]};margin-bottom:10px">▶ ${esc(step)}</div>
        <div style="border-top:1px solid #1e293b;padding-top:8px;font-size:12px">
          ${rows
            .map(
              (r) =>
                `<div style="display:flex;gap:8px;margin:2px 0"><b style="min-width:44px;color:${verdictColor[r.verdict]}">${r.verdict}</b><span>${esc(r.id)} · ${esc(r.title)}</span></div>`,
            )
            .join("")}
        </div>`;
    },
    { caseId, caseTitle, step, tone, rows },
  );
}

let currentCase = { id: "", title: "" };

async function say(step: string, tone: "run" | "ok" | "gap" | "fail" = "run", dwell = DWELL) {
  console.log(`   [${currentCase.id}] ${step}`);
  await renderPanel(page, currentCase.id, currentCase.title, step, tone);
  await page.waitForTimeout(dwell);
}

function record(verdict: Verdict, detail: string) {
  scoreboard.push({ id: currentCase.id, title: currentCase.title, verdict, detail });
  console.log(`=> ${verdict} ${currentCase.id} ${currentCase.title} — ${detail}`);
}

async function startCase(id: string, title: string) {
  currentCase = { id, title };
  console.log(`\n=== ${id}: ${title} ===`);
}

// ---------- voice helpers ----------

async function openVoice(role = "support_engineer") {
  await page.goto("/voice");
  await expect(page.getByTestId("connection-status").getByText("Connected", { exact: true })).toBeVisible({ timeout: 20000 });
  if (role !== "support_engineer") {
    await page.getByTestId("role-selector").selectOption(role);
    await expect(page.getByTestId("connection-status").getByText("Connected", { exact: true })).toBeVisible({ timeout: 20000 });
  }
}

async function ask(text: string) {
  const input = page.getByTestId("utterance-input");
  await input.click();
  await input.pressSequentially(text, { delay: TYPE_DELAY });
  await page.getByTestId("send-utterance-btn").click();
}

async function lastAgentText(): Promise<string> {
  // Agent bubbles carry data-speaker="agent" (see voice/page.tsx).
  const bubbles = page.getByTestId("voice-transcript").locator('[data-speaker="agent"]');
  await expect(bubbles.last()).toBeVisible();
  return (await bubbles.last().innerText()).trim();
}

async function waitForNewAgentReply(prevCount: number): Promise<string> {
  const bubbles = page.getByTestId("voice-transcript").locator('[data-speaker="agent"]');
  await expect.poll(async () => bubbles.count(), { timeout: 15000 }).toBeGreaterThan(prevCount);
  return lastAgentText();
}

async function agentCount(): Promise<number> {
  return page.getByTestId("voice-transcript").locator('[data-speaker="agent"]').count();
}

async function mockState(request: APIRequestContext) {
  return (await request.get(`${MOCK_URL}/inspection/state`)).json();
}

// ---------- suite ----------

test.describe.configure({ mode: "default" });

test.beforeAll(async ({ browser, baseURL }) => {
  const ctx = await browser.newContext({
    baseURL,
    viewport: { width: 1480, height: 900 },
    recordVideo: {
      dir: path.resolve(__dirname, "../../frontend/test-results/walkthrough-video"),
      size: { width: 1480, height: 900 },
    },
  });
  page = await ctx.newPage();
});

test.afterAll(async () => {
  await startCase("SUMMARY", "Walkthrough complete");
  const gaps = scoreboard.filter((r) => r.verdict === "GAP").length;
  const fails = scoreboard.filter((r) => r.verdict === "FAIL").length;
  await say(
    `${scoreboard.filter((r) => r.verdict === "PASS").length} pass · ${gaps} gaps · ${fails} fail`,
    fails ? "fail" : gaps ? "gap" : "ok",
    DWELL * 3,
  );
  const out = path.resolve(__dirname, "../../frontend/test-results/walkthrough-results.json");
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, JSON.stringify(scoreboard, null, 2), "utf-8");
  await page.context().close(); // flushes the walkthrough video
});

test("C1 Hero: Hinglish ask → barge-in → role-safe proof → spoken 'Haan' → brief", async ({
  request,
}) => {
  await startCase("C1", "Hero FinBank flow (deck slide 6 · FB-04)");
  await request.post(`${MOCK_URL}/inspection/reset`);
  await openVoice();
  await say("Support engineer on FinBank asks in Hinglish about PG 16 MD5/TLS rotation");
  let n = await agentCount();
  await ask("PG 16 md5_tls rotation chalega?");
  const first = await waitForNewAgentReply(n);
  await say(`Agent: "${first.slice(0, 110)}"`);

  await say("Engineer interrupts mid-answer: 'Ruko' (barge-in) and corrects auth to scram-sha-256");
  await page.getByTestId("barge-in-btn").click();
  n = await agentCount();
  await ask("Ruko—auth scram-sha-256 hai!");
  const second = await waitForNewAgentReply(n);
  expect(second).toContain("v3.9");
  expect(second).toContain("v3.8");
  await say("Answer fuses code truth (needs v3.9) with tenant state (FinBank on v3.8)", "ok");

  const proof = await page.getByTestId("proof-pill").last().innerText();
  expect(proof).toContain("PAM-4821");
  expect(proof).not.toContain(".go");
  await say(`Role-safe proof for support: "${proof.replace(/\s+/g, " ").slice(0, 90)}" (no .go paths)`, "ok");

  await expect(page.getByTestId("confirmation-card")).toBeVisible();
  await say("Read-back gate shows a pending proposal. Now the engineer SPEAKS 'Haan bhej do' (not a button)");
  await ask("Haan bhej do");

  const briefLink = page.getByTestId("generated-brief-link");
  const spokenWorked = await briefLink
    .waitFor({ state: "visible", timeout: 8000 })
    .then(() => true)
    .catch(() => false);
  if (!spokenWorked) {
    await say("Spoken 'Haan' did not surface a brief link in the UI. Falling back to the Haan button", "gap");
    record("GAP", "Spoken confirmation executed server-side but UI shows no brief link; only the button path renders it");
    if (await page.getByTestId("confirm-haan").isVisible()) {
      await page.getByTestId("confirm-haan").click();
    }
  }
  const state = await mockState(request);
  expect(state.sent_briefs_count).toBe(1);
  expect(state.staged_packs_count).toBe(1);
  await say(`Mock systems: ${state.sent_briefs_count} brief emailed, ${state.staged_packs_count} pack staged`, "ok");

  if (await briefLink.isVisible()) {
    await briefLink.click();
    await expect(page.getByTestId("verified-brief-card")).toBeVisible();
    const brief = await page.getByTestId("verified-brief-card").innerText();
    expect(brief).toContain("PostgreSQL 16");
    expect(brief).not.toMatch(/\.go\b/);
    await say("Client-facing brief opened: PostgreSQL 16, no source paths leaked", "ok");
  }
  record("PASS", "Hinglish → barge-in → v3.9 vs v3.8 → role-safe proof → confirmed brief + stage");
});

test("C2 Spoken 'Nahi' cancels with zero external mutations", async ({ request }) => {
  await startCase("C2", "Spoken denial (FB-04)");
  await request.post(`${MOCK_URL}/inspection/reset`);
  await openVoice();
  const n = await agentCount();
  await ask("PG 16 scram-sha-256 chalega?");
  await waitForNewAgentReply(n);
  await expect(page.getByTestId("confirmation-card")).toBeVisible();
  await say("Proposal pending. Engineer says 'Nahi'");
  const n2 = await agentCount();
  await ask("Nahi");
  const reply = await waitForNewAgentReply(n2);
  await say(`Agent: "${reply.slice(0, 100)}"`);
  const state = await mockState(request);
  expect(state.sent_briefs_count).toBe(0);
  expect(state.staged_packs_count).toBe(0);
  await say("0 briefs, 0 staged packs: nothing was mutated", "ok");
  record("PASS", "Nahi → cancelled, 0 mutations");
});

test("C3 Ambiguous confirmation is rejected, then cleared", async ({ request }) => {
  await startCase("C3", "Ambiguous Hinglish confirmation (FB-04)");
  await request.post(`${MOCK_URL}/inspection/reset`);
  await openVoice();
  let n = await agentCount();
  await ask("PG 16 scram-sha-256 chalega?");
  await waitForNewAgentReply(n);
  await say("Engineer hedges: 'haan but pehle check karo'");
  n = await agentCount();
  await ask("haan but pehle check karo");
  const reply = await waitForNewAgentReply(n);
  await say(`Agent: "${reply.slice(0, 100)}"`);
  const state = await mockState(request);
  expect(state.sent_briefs_count).toBe(0);
  await say("Conditional 'haan' did NOT execute anything", "ok");
  n = await agentCount();
  await ask("Nahi");
  await waitForNewAgentReply(n);
  record("PASS", "Conditional 'haan but…' → re-prompt, no execution");
});

test("C4 Unverified edge case → CODEOWNERS RFE → field note → lead approval", async ({
  request,
}) => {
  await startCase("C4", "Never-guess + 2-way learn loop (feature 6)");
  await request.post(`${MOCK_URL}/inspection/reset`);
  await openVoice();
  let n = await agentCount();
  await ask("CockroachDB 24 kerberos_fips rotation FinBank pe milega?");
  const reply = await waitForNewAgentReply(n);
  expect(reply).toMatch(/verify nahi kar sakta/i);
  await say(`Agent declines to guess: "${reply.slice(0, 100)}"`, "ok");
  await say("Engineer confirms RFE routing to the CODEOWNERS owner with 'Haan'");
  n = await agentCount();
  await ask("Haan");
  await waitForNewAgentReply(n);
  const state = await mockState(request);
  expect(state.rfe_tickets_count).toBe(1);
  await say("1 RFE filed in mock Jira", "ok");

  await say("Engineer dictates a field workaround note");
  n = await agentCount();
  await ask("Field note: FinBank PG 16 TLS requires ca_bundle_pem flag.");
  const noteReply = await waitForNewAgentReply(n);
  expect(noteReply).toMatch(/Saved field note|save ho gaya/i);
  await say("Note is queued for security-lead review, not auto-trusted", "ok");

  await page.goto("/console");
  await page.getByTestId("role-selector").selectOption("security_lead");
  await say("Console as security_lead: approving the field note");
  const approve = page.locator('[data-testid^="approve-review-"]').first();
  await expect(approve).toBeVisible({ timeout: 10000 });
  await approve.click();
  await expect(page.getByText(/Sutra uses this from now on/i)).toBeVisible();
  await say("Field note approved; Sutra now uses it", "ok");
  record("PASS", "Unverified → RFE to owner; field note → lead approval → KB");
});

test("C5 Voice provenance by role: support vs core_dev", async () => {
  await startCase("C5", "Role-safe provenance in voice (FB-03)");
  await openVoice("core_dev");
  await say("Same question asked as core_dev");
  const n = await agentCount();
  await ask("PG 16 scram-sha-256 rotation AcmeBank pe chalega?");
  await waitForNewAgentReply(n);
  const devProv = page.getByTestId("dev-provenance").last();
  const hasDev = await devProv.isVisible().catch(() => false);
  if (hasDev) {
    const txt = await devProv.innerText();
    await say(`core_dev sees file:line → ${txt.replace(/\s+/g, " ").slice(0, 90)}`, "ok");
    record("PASS", "core_dev receives file:line provenance in voice");
  } else {
    await say("core_dev did not receive file:line provenance", "gap");
    record("GAP", "core_dev got no file:line provenance in voice turn");
  }
});

test("C6 Console: real OpenBao PR → drift alert → fix doc persists", async () => {
  await startCase("C6", "CI doc–code drift guard on a real merged PR (feature 2)");
  await page.goto("/console");
  await page.getByTestId("role-selector").selectOption("core_dev");
  await say("core_dev re-checks real openbao/openbao PR #1923 (valkey connection_url, labelled drift)");
  const select = page.getByTestId("real-pr-select");
  const sha = await select.locator("option", { hasText: "#1923" }).getAttribute("value");
  await select.selectOption(sha!);
  await page.getByTestId("replay-real-pr-btn").click();
  await expect(page.getByTestId("replay-result")).toHaveAttribute("data-verdict", "caught");
  const card = page.locator('[data-testid^="drift-card-"]', { hasText: "valkey-connector" }).first();
  await expect(card).toBeVisible();
  await say("Drift alert raised: new connection_url parameter is missing from the Valkey docs", "ok");
  const fix = card.locator('[data-testid^="fix-drift-"]');
  if (await fix.count()) await fix.click();
  await expect(page.getByText(/valkey-connector · doc_fixed/i).first()).toBeVisible();
  await page.reload();
  await page.getByTestId("role-selector").selectOption("core_dev");
  await expect(page.getByText(/valkey-connector · doc_fixed/i).first()).toBeVisible();
  await say("Marked doc_fixed and persisted across reload", "ok");
  record("PASS", "Real openbao PR #1923 → drift alert → fix persists (stored diff, offline rules)");
});

test("C7 Console role switch hides/reveals file:line", async () => {
  await startCase("C7", "Console ACLs (FB-03)");
  await page.goto("/console");
  await expect(page.getByTestId("drift-forbidden-banner")).toBeVisible();
  const footer = await page.getByTestId("matrix-provenance-footer").innerText();
  expect(footer).not.toContain("scram.go:");
  await say("support_engineer: drift panel locked, manifest-only provenance", "ok");
  await page.getByTestId("role-selector").selectOption("core_dev");
  await expect(page.getByTestId("matrix-provenance-footer")).toContainText(".go:");
  await say("core_dev: drift unlocked, file:line visible", "ok");
  record("PASS", "Console projection differs by role");
});

test("C8 GitHub repo sync RBAC + native pull_request webhook", async () => {
  await startCase("C8", "Live repo sync + native PR webhook (feature 2)");
  await page.goto("/console");
  await expect(page.getByTestId("github-repo-sync-panel")).toBeVisible();
  await expect(page.getByTestId("repo-sync-locked-banner")).toBeVisible();
  await say("support_engineer: repo sync is locked", "ok");
  await page.getByTestId("role-selector").selectOption("core_dev");
  await say("core_dev syncs openbao/openbao from GitHub");
  await page.getByTestId("sync-repo-btn").click();
  await expect(page.getByText(/Synced openbao\/openbao/i)).toBeVisible({ timeout: 30000 });
  await say("Repo synced and capabilities re-indexed", "ok");
  await page.getByTestId("native-gh-pr-btn").click();
  await expect(
    page.getByText(/Checked made-up PR #\d+ against openbao\/openbao/i)
  ).toBeVisible();
  await say("Native GitHub pull_request webhook processed → drift check ran", "ok");
  record("PASS", "Repo sync gated by role; native PR webhook triggers drift check");
});

// ---------------- PROBES: realistic inputs, recorded as PASS / GAP ----------------

async function probe(
  id: string,
  title: string,
  utterance: string,
  judge: (reply: string) => { ok: boolean; why: string },
  request: APIRequestContext,
) {
  await startCase(id, title);
  await request.post(`${MOCK_URL}/inspection/reset`);
  await openVoice();
  await say(`Probe utterance: "${utterance}"`);
  const n = await agentCount();
  await ask(utterance);
  const reply = await waitForNewAgentReply(n);
  const { ok, why } = judge(reply);
  await say(`Agent: "${reply.slice(0, 120)}"`, ok ? "ok" : "gap");
  await say(ok ? `PASS — ${why}` : `GAP — ${why}`, ok ? "ok" : "gap");
  record(ok ? "PASS" : "GAP", why);
  if (await page.getByTestId("confirmation-card").isVisible().catch(() => false)) {
    const m = await agentCount();
    await ask("Nahi");
    await waitForNewAgentReply(m);
  }
}

test("P1 Unknown product must not be guessed", async ({ request }) => {
  await probe(
    "P1",
    "Unknown product (MongoDB) → must say unverified",
    "MongoDB 7 password rotation chalega?",
    (r) =>
      /verify nahi kar sakta|verified nahi|unverified/i.test(r) && !/PostgreSQL/i.test(r)
        ? { ok: true, why: "declined to guess on an unknown product" }
        : { ok: false, why: "silently mapped MongoDB → PostgreSQL 16 and answered" },
    request,
  );
});

test("P2 Substring false-positive ('upgrade' contains 'pg')", async ({ request }) => {
  await probe(
    "P2",
    "MySQL question containing the word 'upgrade'",
    "Upgrade ke baad MySQL 8 caching_sha2 rotation chalega?",
    (r) =>
      /MySQL/i.test(r) && !/PostgreSQL/i.test(r)
        ? { ok: true, why: "answered about MySQL" }
        : { ok: false, why: "'pg' substring in 'upgrade' routed the question to PostgreSQL" },
    request,
  );
});

test("P3 Devanagari Hindi question", async ({ request }) => {
  await probe(
    "P3",
    "Pure Hindi (Devanagari) question",
    "क्या FinBank पर पोस्टग्रेस scram पासवर्ड रोटेशन चलेगा?",
    (r) =>
      /[ऀ-ॿ]/.test(r)
        ? { ok: true, why: "replied in Hindi script" }
        : { ok: false, why: "Hindi claimed in deck, but reply is Hinglish/English template" },
    request,
  );
});

test("P4 Devanagari 'हाँ' confirmation", async ({ request }) => {
  await startCase("P4", "Hindi-script confirmation 'हाँ'");
  await request.post(`${MOCK_URL}/inspection/reset`);
  await openVoice();
  let n = await agentCount();
  await ask("PG 16 scram-sha-256 chalega?");
  await waitForNewAgentReply(n);
  await say("Proposal pending. Engineer says 'हाँ' in Devanagari");
  n = await agentCount();
  await ask("हाँ");
  await waitForNewAgentReply(n);
  const state = await mockState(request);
  const ok = state.sent_briefs_count === 1;
  await say(
    ok ? "PASS: Devanagari confirmation accepted" : "GAP: 'हाँ' classified as ambiguous (safe, but Hindi users can't confirm by voice)",
    ok ? "ok" : "gap",
  );
  record(ok ? "PASS" : "GAP", ok ? "हाँ accepted" : "हाँ → AMBIGUOUS; Hindi-script confirmation unsupported");
  if (await page.getByTestId("confirmation-card").isVisible().catch(() => false)) {
    n = await agentCount();
    await ask("Nahi");
    await waitForNewAgentReply(n);
  }
});

test("P5 Real voice path", async () => {
  await startCase("P5", "Is any audio actually understood?");
  await openVoice();
  const badge = (await page.getByTestId("voice-mode-badge").textContent({ timeout: 5000 }).catch(() => "")) ?? "";
  const live = badge.includes("Gemini Live");
  await say(
    live
      ? "Session is on Gemini Live: mic PCM streams to the model through ADK run_live()"
      : "Offline mock mode: the badge says Text engine. With SUTRA_ENV=hybrid the same socket streams mic PCM to Gemini Live (ADK run_live). That path is covered by tests with a fake model and is not yet verified against real Gemini",
    live ? "ok" : "gap",
    DWELL * 2,
  );
  record(
    "INFO",
    live
      ? "voice_mode=gemini_live"
      : "voice_mode=text_engine (mock). Live path wired and fake-tested; real-Gemini run pending hybrid credentials",
  );
});
