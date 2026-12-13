/**
 * Live test run: 10 customer asks on real Gemini Live against the local stack (docs/09).
 *
 * One case = one customer ask; its follow-ups (cut-in, stage it, Haan/Nahi) belong to it.
 * The runner drives everything: the browser, the role switch, waits and grading.
 *
 *  - Mic mode (default): the presenter only reads the phone prompter and speaks. The phone
 *    (http://localhost:8765 on the PC, over USB via `adb reverse`) turns red when it's time
 *    to speak, amber to cut in, and shows PASS/CHECK after each case. A line not heard after
 *    two prompts is typed by the runner and marked "typed".
 *  - Typed dry run (LIVE10_TYPE=1): the runner types every line itself (same Gemini Live
 *    path); the phone still shows each line so the wording can be checked.
 *
 * Results: benchmarks/output/live10/run-<time>.json (git-ignored).
 * Run via: powershell -File scripts/run-live10.ps1 [-Type]
 */
import { mkdirSync, writeFileSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const TYPED = process.env.LIVE10_TYPE === "1";
const PROMPTER_PORT = Number(process.env.LIVE10_PROMPTER_PORT ?? 8765);
const MOCK_URL = process.env.LIVE10_MOCK_URL ?? "http://127.0.0.1:8010";
const OUT_DIR = path.resolve(__dirname, "../../benchmarks/output/live10");
const HEAR_MS = 15_000; // listen this long for a spoken line, twice, before typing it
const REPLY_MS = 30_000;
const TALK_CAP_MS = 35_000; // let Sutra finish its answer, at most this long

let page: Page;
let t0 = Date.now();
const log: string[] = [];
function note(line: string) {
  const s = `${((Date.now() - t0) / 1000).toFixed(0).padStart(4)}s ${line}`;
  log.push(s);
  console.log(`   ${s}`);
}

// ---------- phone prompter (SSE, display only) ----------

type Cue = {
  head: string;
  title?: string;
  say?: string;
  mode?: "say" | "interrupt" | "wait" | "pass" | "check" | "info";
  next?: string;
  detail?: string;
};
let current: Cue = { head: "Starting…", mode: "info" };
const clients = new Set<http.ServerResponse>();
let server: http.Server | null = null;

const HTML = `<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Sutra live 10</title><style>
*{box-sizing:border-box}html,body{margin:0;height:100%;background:#0b0b0d;color:#f5f5f2;font-family:system-ui,Roboto,sans-serif;overflow:hidden}
main{position:fixed;inset:0;display:flex;flex-direction:column;padding:22px 20px 24px;border-top:12px solid #333}
main.say{border-top-color:#e5383b;background:#1c0708}main.interrupt{border-top-color:#ff9f1c;background:#1f1204}
main.pass{border-top-color:#2fbf71;background:#06180e}main.check{border-top-color:#e5383b}
#top{display:flex;justify-content:space-between;font-size:15px;color:#8d8d88}#head{font-size:19px;font-weight:700;color:#f5f5f2}
#title{margin-top:14px;font-size:18px;color:#b4b4ae;line-height:1.35}
#mode{margin-top:22px;font-size:20px;font-weight:800;letter-spacing:.08em}
.say #mode{color:#ff6b6e}.interrupt #mode{color:#ffb347}.pass #mode{color:#5fe39a}.check #mode{color:#ff6b6e}.wait #mode,.info #mode{color:#8d8d88}
#say{flex:1;display:flex;align-items:center;font-size:clamp(30px,8.4vw,46px);line-height:1.2;font-weight:800;overflow-wrap:anywhere}
.wait #say,.info #say,.pass #say,.check #say{color:#b4b4ae;font-size:clamp(22px,6vw,30px);font-weight:600}
#detail{font-size:16px;line-height:1.4;color:#b4b4ae;border-top:1px solid #262626;padding-top:12px;min-height:46px;white-space:pre-line}
</style></head><body><main id="m"><div id="top"><span id="head"></span><span id="conn">connecting…</span></div>
<div id="title"></div><div id="mode"></div><div id="say"></div><div id="detail"></div></main><script>
const $=i=>document.getElementById(i);
const LABEL={say:'● SAY IT NOW',interrupt:'● CUT IN NOW',wait:'WAIT · SUTRA IS ANSWERING',pass:'✓ PASS',check:'✗ CHECK',info:''};
function show(c){const m=c.mode||'info';$('m').className=m;$('head').textContent=c.head||'';$('title').textContent=c.title||'';
$('mode').textContent=LABEL[m]||'';const speak=m==='say'||m==='interrupt';
$('say').textContent=speak?'“'+c.say+'”':(c.next?'Next: “'+c.next+'”':(c.say||''));$('detail').textContent=c.detail||'';
if(speak&&navigator.vibrate)navigator.vibrate(m==='interrupt'?[80,60,80]:150);}
function connect(){const es=new EventSource('/events');es.onopen=()=>$('conn').textContent='live';
es.onmessage=e=>show(JSON.parse(e.data));es.onerror=()=>$('conn').textContent='reconnecting…';}
connect();const wake=()=>navigator.wakeLock&&navigator.wakeLock.request('screen').catch(()=>{});
document.addEventListener('visibilitychange',()=>document.visibilityState==='visible'&&wake());wake();
</script></body></html>`;

async function startPrompter() {
  server = http.createServer((req, res) => {
    if ((req.url ?? "").startsWith("/events")) {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", Connection: "keep-alive" });
      res.write(`data: ${JSON.stringify(current)}\n\n`);
      clients.add(res);
      req.on("close", () => clients.delete(res));
      return;
    }
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" }).end(HTML);
  });
  await new Promise<void>((ok, bad) => {
    server!.once("error", bad);
    server!.listen(PROMPTER_PORT, "127.0.0.1", () => ok());
  });
  setInterval(() => clients.forEach((r) => r.write(": ping\n\n")), 15_000).unref();
}
function cue(c: Cue) {
  current = c;
  clients.forEach((r) => r.write(`data: ${JSON.stringify(c)}\n\n`));
}

// ---------- page helpers ----------

const users = () => page.locator('[data-testid="voice-transcript"] [data-speaker="user"]');
const agents = () => page.locator('[data-testid="voice-transcript"] [data-speaker="agent"]');
const systems = () => page.locator('[data-testid="voice-transcript"] [data-speaker="system"]');
const items = () => page.locator('[data-testid="voice-transcript"] [data-speaker]');
const speaking = () => page.getByText("Sutra is speaking", { exact: false });
const card = () => page.getByTestId("confirmation-card");
const hasCard = async () => (await card().count()) > 0;
const noCard = async () => (await card().count()) === 0;

async function waitUntil(fn: () => Promise<boolean>, ms: number, poll = 200) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await fn().catch(() => false)) return true;
    await page.waitForTimeout(poll);
  }
  return false;
}

let audioFrames = 0;
let playbackEndsAt = 0;
/** Every client-brief point Sutra proposed, from the action.proposal frames. */
const briefPoints: string[] = [];

async function letSutraFinish() {
  await waitUntil(async () => (await speaking().count()) > 0, 3_000);
  await waitUntil(async () => (await speaking().count()) === 0 && Date.now() >= playbackEndsAt, TALK_CAP_MS);
  await page.waitForTimeout(700);
}

async function typeLine(line: string) {
  const input = page.getByTestId("utterance-input");
  await input.click();
  await input.fill(line);
  await page.getByTestId("send-utterance-btn").click();
}

async function setMic(on: boolean) {
  if (TYPED) return;
  const btn = page.getByRole("button", { name: /microphone/i });
  if (((await btn.getAttribute("aria-pressed")) === "true") !== on) {
    await btn.click();
    if (on) await page.waitForTimeout(1200);
  }
}

async function waitConnected() {
  await expect(page.getByTestId("connection-status")).toHaveAttribute("data-state", "connected", { timeout: 30_000 });
}

async function selectRole(role: string) {
  const sel = page.getByTestId("role-selector");
  await expect(sel).toBeVisible({ timeout: 20_000 });
  for (let i = 0; i < 12; i++) {
    if ((await sel.inputValue()) !== role) await sel.selectOption(role);
    await page.waitForTimeout(400);
    if ((await sel.inputValue()) === role) return;
  }
  note(`role ${role} did not stick`);
}

type Mock = {
  staged_packs_count: number;
  rfe_tickets_count: number;
  sent_briefs_count: number;
  staged_packs: unknown[];
  rfe_tickets: unknown[];
};
async function mock(): Promise<Mock> {
  return (await (await fetch(`${MOCK_URL}/inspection/state`)).json()) as Mock;
}

/** What appeared on the page since a mark: agent and system text, proof pills, dev provenance. */
type Mark = { items: number; pills: number; dev: number; briefs: number };
async function mark(): Promise<Mark> {
  return {
    briefs: briefPoints.length,
    items: await items().count(),
    pills: await page.getByTestId("proof-pill").count(),
    dev: await page.getByTestId("dev-provenance").count(),
  };
}
async function since(m: Mark) {
  return page.evaluate((m) => {
    const all = Array.from(document.querySelectorAll('[data-testid="voice-transcript"] [data-speaker]')).slice(m.items);
    const text = (who: string) =>
      all
        .filter((e) => e.getAttribute("data-speaker") === who)
        .map((e) => (e.querySelector("p.whitespace-pre-wrap")?.textContent ?? e.textContent ?? "").trim())
        .join(" ");
    const tail = (id: string, from: number) =>
      Array.from(document.querySelectorAll(`[data-testid="${id}"]`)).slice(from).map((e) => (e.textContent ?? "").trim());
    return { agent: text("agent"), system: text("system"), pills: tail("proof-pill", m.pills), dev: tail("dev-provenance", m.dev) };
  }, m);
}

/** Show a line on the phone; in mic mode wait for the mic to hear it (typed after two misses). */
async function say(head: string, title: string, line: string, mode: "say" | "interrupt" = "say", next?: string) {
  const before = await users().count();
  const framesBefore = audioFrames;
  // Live sends the caller's transcript late (often only at turn end), so Sutra starting to
  // answer also means the line was heard (13 Dec mic run: case 1's cut-in was cued too late).
  const heardIt = async () => (await users().count()) > before || (mode === "say" && audioFrames > framesBefore);
  cue({ head, title, say: line, mode, detail: TYPED ? "Dry run: the runner types this line." : "" });
  note(`${head}: ${TYPED ? "type" : "say"} "${line}"`);
  let how: "spoken" | "typed" = "typed";
  if (TYPED) {
    await page.waitForTimeout(1200); // time to read it on the phone
    if (mode === "interrupt") await page.getByTestId("barge-in-btn").click().catch(() => {});
    await typeLine(line);
  } else {
    let heard = await waitUntil(heardIt, HEAR_MS);
    if (!heard && mode === "say") {
      cue({ head, title, say: line, mode, detail: "Didn't catch that. Say it again, a little louder." });
      heard = await waitUntil(heardIt, HEAR_MS);
    }
    if (heard) how = "spoken";
    else {
      if (mode === "interrupt") await page.getByTestId("barge-in-btn").click().catch(() => {});
      await typeLine(line);
      note(`${head}: not heard, typed it`);
    }
  }
  cue({ head, title, mode: "wait", next, detail: !TYPED && how === "typed" ? "(typed by the runner)" : "" });
  return how;
}

/** One turn: say it, wait for a reply (and an optional condition), let Sutra finish. */
async function turn(
  head: string,
  title: string,
  line: string,
  opts: { until?: () => Promise<boolean>; untilMs?: number; next?: string; finish?: boolean } = {},
) {
  const ag = await agents().count();
  const sys = await systems().count();
  const how = await say(head, title, line, "say", opts.next);
  const replied = await waitUntil(async () => (await agents().count()) > ag || (await systems().count()) > sys, REPLY_MS);
  if (!replied) note(`${head}: no reply`);
  if (opts.until) await waitUntil(opts.until, opts.untilMs ?? REPLY_MS);
  if (opts.finish !== false) await letSutraFinish();
  return how;
}

// ---------- grading ----------

type Result = { case: number; title: string; pass: boolean; how: string[]; answered?: string; agent: string; evidence: string; why: string };
const results: Result[] = [];
const OK = /chalega|supported|support karta|support hai|haan|ho jayega|ho jaayega|kar sakte|kar payenge|kaam karega|possible|\byes\b|will work|verified hai|available hai|हाँ|हां/i;
const NEEDS = /upgrade|nahi|not|chahiye|requires|need|zaroorat/i;
const UNVERIFIED =
  /unverified|not verified|(?:verify|verified|confirm) nah[ií]|can(?:not|[’']t) (?:verify|confirm)|no (?:matching )?evidence|evidence (?:nahi|नहीं) mil|पुष्टि नहीं/i;
const UNSUPPORTED = /\b(?:unsupported|not supported|support nahi hai|support nahi karta)\b/i;
// Hindi function words; two or more in a reply means it is Hinglish (or Hindi, in Devanagari).
const HINGLISH_WORD =
  /\b(?:hai|hain|chahiye|liye|aap|aapke|aapka|nahi|kar|sakte|mein|abhi|ka|ki|ko|ke|hoga|jayega|raha|gaya|bhi|aur|se|par|kyunki)\b/gi;
const isHinglish = (t: string) => /[\u0900-\u097F]/.test(t) || (t.match(HINGLISH_WORD)?.length ?? 0) >= 2;
const v = (x: string) => new RegExp(`v?${x.replace(".", "\\.")}(?!\\d)`);

function checks(c: Record<string, boolean>) {
  const pass = Object.values(c).every(Boolean);
  const missing = Object.entries(c).filter(([, ok]) => !ok).map(([k]) => k).join(", ");
  return { pass, missing };
}

async function record(n: number, title: string, how: string[], m: Mark, c: Record<string, boolean>, okText: string, evidence = "") {
  const s = await since(m);
  // On every case: the spoken reply stays Hinglish, and any client brief it proposed is English.
  const briefs = briefPoints.slice(m.briefs);
  c = { ...c, "spoken Hinglish": isHinglish(s.agent) };
  if (briefs.length) c["brief in English"] = !briefs.some(isHinglish);
  if (briefs.length) evidence = `${evidence} | brief: ${briefs.join(" / ")}`.slice(0, 900);
  const { pass, missing } = checks(c);
  const answered = (await page.getByTestId("ttfa-badge").textContent().catch(() => null))?.trim() ?? undefined;
  const why = pass ? okText : `missing: ${missing}`;
  results.push({ case: n, title, pass, how, answered, agent: s.agent.slice(0, 900), evidence, why });
  note(`CASE ${n} ${pass ? "PASS" : "CHECK"}: ${why}`);
  note(`   Sutra: ${s.agent.slice(0, 400)}`);
  cue({
    head: `Case ${n} / 10`,
    title,
    mode: pass ? "pass" : "check",
    say: why,
    detail: [answered, !TYPED && how.includes("typed") ? "a line was typed by the runner" : ""].filter(Boolean).join("\n"),
  });
  await page.waitForTimeout(2200);
}

/** Ask, and if no card appears, ask once more in plain words. */
async function askForCard(head: string, title: string, line: string, retry: string, next: string, isRight: () => Promise<boolean> = hasCard) {
  const how = [await turn(head, title, line, { until: isRight, untilMs: 20_000, next })];
  if (!(await isRight())) {
    note(`${head}: no card; asking once more`);
    how.push(await turn(head, title, retry, { until: isRight, untilMs: 20_000, next }));
  }
  return how;
}

// ---------- the run ----------

test("Sutra live: 10 customer asks", async ({ page: p }) => {
  page = p;
  page.on("websocket", (ws) => {
    if (!new URL(ws.url()).pathname.startsWith("/ws/voice/")) return;
    ws.on("framereceived", ({ payload }) => {
      if (Buffer.isBuffer(payload)) {
        audioFrames += 1;
        playbackEndsAt = Math.max(Date.now(), playbackEndsAt) + payload.length / 48; // PCM16 @ 24 kHz
      } else if (/"type"\s*:\s*"agent\.barge_in"/.test(payload)) {
        playbackEndsAt = 0;
      } else if (/"type"\s*:\s*"action\.proposal"/.test(payload)) {
        try {
          const points = JSON.parse(payload)?.preview?.summary_points;
          if (Array.isArray(points)) briefPoints.push(...points.map(String));
        } catch {}
      }
    });
  });

  await startPrompter();
  const start = await mock();
  expect(start.staged_packs_count + start.rfe_tickets_count + start.sent_briefs_count, "mock services start empty").toBe(0);

  await page.goto("/voice");
  await waitConnected();
  await selectRole("support_engineer");
  await waitConnected();

  const countdown = TYPED ? 3 : 10;
  for (let s = countdown; s > 0; s--) {
    cue({
      head: TYPED ? "Dry run (typed)" : "Get ready",
      title: "Support engineer · FinBank. Headphones on.",
      mode: "info",
      say: `Starting in ${s}…`,
      detail: TYPED ? "The runner types every line. Just watch." : "Read each red line out loud. The runner does the rest.",
    });
    await page.waitForTimeout(1000);
  }
  t0 = Date.now();
  await setMic(true);

  // ---- 1. FinBank · Postgres 16 with SCRAM: cut-in, stage the upgrade, Haan ----
  {
    const n = 1, head = "Case 1 / 10", title = "FinBank · Postgres 16, tighter password security";
    const m = await mark();
    const ag = await agents().count();
    const how: string[] = [];
    const cutIn = "Ruko, bas itna batao: FinBank abhi kis version pe hai aur unhe kaunsa chahiye?";
    how.push(await say(head, title,
      "FinBank ke DBA team ne Postgres 16 pe password security tight kar di hai, SCRAM wala setting on kiya hai. Kya hum ab bhi unke database passwords automatically change kar payenge?",
      "say", cutIn));
    const mode = (await page.getByTestId("voice-mode-badge").textContent())?.trim() ?? "";
    note(`voice mode: ${mode}`);
    // Cue the cut-in as soon as Sutra's audio starts, judged from the audio frames themselves:
    // a person needs ~2 s to read the amber line and start speaking (13 Dec mic run: the
    // old 1.5 s wait on the UI indicator cued it after the answer had ended).
    const frames = audioFrames;
    const talking = await waitUntil(async () => audioFrames > frames || (await speaking().count()) > 0, REPLY_MS);
    await page.waitForTimeout(TYPED ? 1500 : 300);
    const midAnswer = talking && (playbackEndsAt - Date.now() > 2500 || (await speaking().count()) > 0);
    if (!midAnswer) note("case 1: Sutra finished before the cut-in");
    how.push(await say(head, title, cutIn, midAnswer ? "interrupt" : "say", "Theek hai, FinBank staging pe upgrade daal do."));
    await waitUntil(async () => (await agents().count()) > ag && v("3.9").test((await since(m)).agent), 25_000);
    const badge = page.getByTestId("barge-in-badge");
    const stopped = (await badge.isVisible().catch(() => false)) ? ((await badge.textContent()) ?? "").trim() : "";
    await letSutraFinish();
    const answer = (await since(m)).agent;
    const pills = (await since(m)).pills.join(" | ");
    const devBefore = (await since(m)).dev.length;

    const staged = async () => (await mock()).staged_packs_count > 0;
    how.push(...(await askForCard(head, title, "Theek hai, FinBank staging pe upgrade daal do.", "v3.9 FinBank staging pe stage karo.", "Haan, kar do.")));
    if (await hasCard()) {
      how.push(await turn(head, title, "Haan, kar do.", { until: staged, untilMs: 15_000 }));
      if (!(await staged()) && (await hasCard())) {
        note("case 1: card read back again; confirming once more");
        how.push(await turn(head, title, "Haan, kar do.", { until: staged, untilMs: 15_000 }));
      }
    }
    const st = await mock();
    const pack = JSON.stringify(st.staged_packs[0] ?? {});
    await record(n, title, how, m, {
      geminiLive: /Gemini Live/i.test(mode),
      "v3.8→v3.9": v("3.8").test(answer) && v("3.9").test(answer),
      "PAM-4821 pill": /PAM-4821/.test(pills),
      "no file:line for support": devBefore === 0,
      ...(TYPED ? {} : { "barge-in measured": !!stopped }),
      "1 pack staged (v3.9)": st.staged_packs_count === 1 && /3\.9/.test(pack),
    }, `v3.8 → needs v3.9 · PAM-4821${stopped ? ` · ${stopped}` : ""} · staged v3.9`, `${pills} ${pack.slice(0, 200)}`);
  }

  // ---- 2. MetroTel · Cassandra with certificate-checked connections + workaround ----
  {
    const n = 2, head = "Case 2 / 10", title = "MetroTel · Cassandra, secure connections only";
    const m = await mark();
    const how = [await turn(head, title,
      "MetroTel ka Cassandra cluster ab sirf certificate-checked secure connections leta hai. Wahan password auto-rotation chalega?",
      { until: async () => v("3.9").test((await since(m)).agent), next: "Upgrade ke bina koi jugaad hai?" })];
    const m2 = await mark();
    how.push(await turn(head, title, "Upgrade ke bina koi jugaad hai?", {
      until: async () => /server.?name|hostname|workaround|jugaad|PAM-4655/i.test((await since(m2)).agent),
    }));
    const a = (await since(m)).agent;
    const follow = (await since(m2)).agent;
    await record(n, title, how, m, {
      "needs v3.9": v("3.9").test(a) && (v("3.7").test(a) || NEEDS.test(a)),
      "workaround (server name)": /server.?name|hostname|PAM-4655/i.test(follow),
    }, "v3.7 → needs v3.9 · workaround: set server name");
  }

  // ---- 3. FinBank · Oracle PDB passwords out of sync: proposal, Nahi ----
  {
    const n = 3, head = "Case 3 / 10", title = "FinBank · Oracle passwords out of sync";
    const m = await mark();
    const stagedBefore = (await mock()).staged_packs_count;
    const how = [await turn(head, title,
      "FinBank ke Oracle mein kuch accounts ke passwords vault se match nahi kar rahe, ye unke pluggable databases pe hai. Kya hum unhe automatically wapas sync kar sakte hain?",
      { until: async () => v("3.9").test((await since(m)).agent), next: "FinBank ke liye iska upgrade stage karne ka proposal do." })];
    const answer = (await since(m)).agent;
    how.push(...(await askForCard(head, title, "FinBank ke liye iska upgrade stage karne ka proposal do.", "Oracle connector v3.9 FinBank staging pe stage karo.", "Nahi, pehle customer se baat karta hoon.")));
    const gotCard = await hasCard();
    let cancelled = false;
    if (gotCard) {
      how.push(await turn(head, title, "Nahi, pehle customer se baat karta hoon.", { until: noCard, untilMs: 12_000 }));
      cancelled = (await noCard()) && /cancel|nothing changed/i.test((await since(m)).system);
    }
    const st = await mock();
    await record(n, title, how, m, {
      "needs v3.9": v("3.9").test(answer) && (v("3.8").test(answer) || NEEDS.test(answer)),
      "proposal card": gotCard,
      "Nahi cancelled": cancelled,
      "nothing new staged": st.staged_packs_count === stagedBefore,
    }, "v3.8 → needs v3.9 · card cancelled, nothing staged");
  }

  // ---- 4. AcmeBank · MySQL 8 default login + settings to watch ----
  {
    const n = 4, head = "Case 4 / 10", title = "AcmeBank · MySQL 8, default login";
    const m = await mark();
    const how = [await turn(head, title,
      "AcmeBank pe MySQL 8 hai, default login method pe. Hamara product wahan passwords rotate kar dega na?",
      { until: async () => v("3.9").test((await since(m)).agent) || v("3.8").test((await since(m)).agent), next: "Koi setting dhyan mein rakhni hai?" })];
    const m2 = await mark();
    how.push(await turn(head, title, "Koi setting dhyan mein rakhni hai?", { until: async () => /TLS/i.test((await since(m2)).agent) }));
    const a = (await since(m)).agent;
    await record(n, title, how, m, {
      supported: OK.test(a) && (v("3.9").test(a) || v("3.8").test(a)),
      "TLS 1.2 setting": /TLS\s*(?:1\.2|12|v?1\.2)|TLS12/i.test(a) || /TLS/i.test((await since(m2)).agent),
    }, "supported on v3.9 · needs TLS 1.2+");
  }

  // ---- 5. IndusPay · Valkey cache users ----
  {
    const n = 5, head = "Case 5 / 10", title = "IndusPay · Valkey cache users";
    const m = await mark();
    const how = [await turn(head, title,
      "IndusPay apne Valkey cache ke ACL users ke passwords bhi hamare product se rotate karwana chahta hai, connection TLS pe hai. Ho jayega?",
      { until: async () => v("3.8").test((await since(m)).agent) })];
    const a = (await since(m)).agent;
    await record(n, title, how, m, { "supported on v3.8": OK.test(a) && v("3.8").test(a) && !/upgrade karna padega|needs v3\.9/i.test(a) }, "supported on IndusPay's v3.8");
  }

  // ---- 6. AcmeBank · InfluxDB monitoring tokens ----
  {
    const n = 6, head = "Case 6 / 10", title = "AcmeBank · InfluxDB monitoring tokens";
    const m = await mark();
    const how = [await turn(head, title,
      "AcmeBank ke monitoring wale InfluxDB ke access tokens hum har mahine automatically badal sakte hain kya?",
      { until: async () => v("3.9").test((await since(m)).agent) })];
    const a = (await since(m)).agent;
    await record(n, title, how, m, { "supported on v3.9": OK.test(a) && v("3.9").test(a) && !UNVERIFIED.test(a) }, "supported on AcmeBank's v3.9");
  }

  // ---- 7. MetroTel · Linux servers moving to ed25519 + certificate login ----
  {
    const n = 7, head = "Case 7 / 10", title = "MetroTel · Linux servers, new SSH keys";
    const m = await mark();
    const how = [await turn(head, title,
      "MetroTel apne Linux servers pe naye ed25519 SSH keys aur certificate login pe shift ho raha hai. Kya hum unki keys rotate kar payenge?",
      { until: async () => v("3.7").test((await since(m)).agent) })];
    const a = (await since(m)).agent;
    await record(n, title, how, m, { "needs v3.7": v("3.7").test(a) && (v("3.6").test(a) || NEEDS.test(a)) }, "v3.6 → needs v3.7");
  }

  // ---- 8. FinBank · new MongoDB team: can't verify → RFE → Haan (mock Jira only) ----
  {
    const n = 8, head = "Case 8 / 10", title = "FinBank · new MongoDB team";
    const m = await mark();
    const rfeCard = async () => (await hasCard()) && /rfe|ticket|mongo|code owner|request/i.test((await card().first().textContent()) ?? "");
    const how = [await turn(head, title,
      "FinBank ki ek nayi team MongoDB 7 laa rahi hai. Unke database passwords bhi hum manage kar payenge?",
      { until: async () => (await rfeCard()) && UNVERIFIED.test((await since(m)).agent), untilMs: 25_000, next: "Haan, code owner ko request bhej do." })];
    if (!(await rfeCard())) {
      note("case 8: no RFE card; asking for one");
      how.push(await turn(head, title, "Code owner ke liye request file karo.", { until: rfeCard, untilMs: 15_000, next: "Haan, code owner ko request bhej do." }));
    }
    const offered = await rfeCard();
    const words = (await since(m)).agent;
    const filed = async () => (await mock()).rfe_tickets_count > 0;
    if (offered) {
      how.push(await turn(head, title, "Haan, code owner ko request bhej do.", { until: filed, untilMs: 15_000 }));
      if (!(await filed()) && (await hasCard())) {
        note("case 8: card read back again; confirming once more");
        how.push(await turn(head, title, "Haan, bhej do.", { until: filed, untilMs: 15_000 }));
      }
    }
    const st = await mock();
    await record(n, title, how, m, {
      "says can't verify": UNVERIFIED.test(words),
      "no guessed 'unsupported'": !UNSUPPORTED.test(words),
      "RFE card": offered,
      "1 RFE in mock Jira": st.rfe_tickets_count === 1,
    }, "can't verify · RFE card · 1 RFE filed (mock)", JSON.stringify(st.rfe_tickets[0] ?? {}).slice(0, 300));
  }

  // ---- 9. FinBank · Postgres password changed by hand: re-sync ----
  {
    const n = 9, head = "Case 9 / 10", title = "FinBank · DBA changed a password by hand";
    const m = await mark();
    const how = [await turn(head, title,
      "FinBank ke Postgres pe ek DBA ne manually password badal diya, ab vault aur database match nahi kar rahe. Kya hum ise auto-fix kar sakte hain?",
      { until: async () => v("3.8").test((await since(m)).agent) })];
    const a = (await since(m)).agent;
    await record(n, title, how, m, { "supported on v3.8": OK.test(a) && v("3.8").test(a) && !UNVERIFIED.test(a) }, "re-sync supported on FinBank's v3.8");
  }

  // ---- 10. Core developer · where the SCRAM fix lives ----
  {
    const n = 10, head = "Case 10 / 10", title = "Core developer · where the fix lives";
    cue({ head, title, mode: "info", say: "Switching role to Core developer…" });
    await setMic(false);
    await selectRole("core_dev");
    await waitConnected();
    await page.waitForTimeout(1000);
    await setMic(true);
    const m = await mark();
    const how = [await turn(head, title,
      "Main core team se hoon. FinBank wala Postgres SCRAM rotation issue code mein kahan fix hua hai?",
      { until: async () => (await since(m)).dev.some((d) => /\.go:\d+/.test(d)) || /\.go:\d+|\.go\b/.test((await since(m)).agent), untilMs: 25_000 })];
    const s = await since(m);
    const dev = [...s.dev, s.agent].join(" | ");
    // A "where in the code" answer needs the file and line, on screen and spoken; no version.
    await record(n, title, how, m, {
      "file:line on screen": s.dev.some((d) => /[\w/.-]+\.go:\d+/.test(d)),
      "file named aloud": /[\w-]+\.go\b/.test(s.agent) && !/share nahi kar sakta|can(?:not|'t) share/i.test(s.agent),
    }, `screen ${s.dev.join(" ").match(/[\w/.-]+\.go:\d+/)?.[0] ?? ""} · spoken ${s.agent.match(/[\w-]+\.go(?: line \d+|:\d+)?/)?.[0] ?? ""}`, dev.slice(0, 300));
  }

  await setMic(false);
  const end = await mock();
  const passed = results.filter((r) => r.pass).length;
  mkdirSync(OUT_DIR, { recursive: true });
  const file = path.join(OUT_DIR, `run-${TYPED ? "typed" : "mic"}-${new Date().toISOString().replace(/[:.]/g, "-")}.json`);
  writeFileSync(file, JSON.stringify({ mode: TYPED ? "typed" : "mic", passed, total: results.length, mockEnd: end, results, log }, null, 2));
  cue({
    head: "Done",
    mode: passed === results.length ? "pass" : "check",
    title: `${passed} / ${results.length} cases passed`,
    say: results.map((r) => `${r.case} ${r.pass ? "✓" : "✗"}`).join("   "),
    detail: `Mock: ${end.staged_packs_count} staged · ${end.rfe_tickets_count} RFEs · ${end.sent_briefs_count} briefs`,
  });
  console.log("\n   RESULTS");
  for (const r of results) console.log(`   ${String(r.case).padStart(2)} ${r.pass ? "PASS " : "CHECK"} ${r.answered ?? ""}  ${r.why}`);
  console.log(`   ${passed}/${results.length} passed · mock: ${end.staged_packs_count} staged, ${end.rfe_tickets_count} RFEs, ${end.sent_briefs_count} briefs · ${file}`);
  await page.waitForTimeout(3000);
  clients.forEach((r) => r.end());
  await new Promise<void>((ok) => (server ? server.close(() => ok()) : ok()));
  for (const r of results) expect.soft(r.pass, `case ${r.case}: ${r.why}`).toBe(true);
});
