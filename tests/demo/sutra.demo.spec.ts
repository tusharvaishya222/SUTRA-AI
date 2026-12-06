/**
 * Sutra demo-video runner (not part of the test suite). Target length: about 2 minutes.
 *
 * Drives the hosted app in real Chrome and never waits for a key press. At each voice step
 * it shows the line to say on the phone prompter and listens for a few seconds; if the mic
 * didn't pick the line up by then, it types the line itself and carries on.
 *
 * Mic mode: the phone page (http://localhost:8765 on the PC, reached from the phone via
 * `adb reverse`) only shows what to say and when. It has no buttons. The recorded desktop
 * shows only short viewer captions (none with DEMO_CAPTIONS=0). Recording is started and
 * stopped with Win+Alt+R (Xbox Game Bar) by the runner itself, unless DEMO_AUTO_RECORD=0.
 *
 * DEMO_TYPE=1 types every line itself and shows everything on the desktop (dry run).
 * Run via: powershell -File scripts/record-demo.ps1
 */
import { execFileSync } from "node:child_process";
import http from "node:http";
import { expect, test, type Page } from "@playwright/test";

const TYPE_ALL = process.env.DEMO_TYPE === "1";
/** How long to listen for the spoken line before typing it instead. */
const SPEAK_TIMEOUT_MS = Number(process.env.DEMO_SPEAK_TIMEOUT_MS ?? 9_000);
const REPLY_TIMEOUT_MS = 25_000;
/** Let Sutra talk at most this long after its answer is on screen before moving on. */
const TALK_CAP_MS = 6_000;
const PROMPTER_PORT = Number(process.env.DEMO_PROMPTER_PORT ?? 8765);
const DESKTOP_CAPTIONS = process.env.DEMO_CAPTIONS !== "0";
const AUTO_RECORD = !TYPE_ALL && process.env.DEMO_AUTO_RECORD !== "0" && process.platform === "win32";

let page: Page;
const log: string[] = [];
let t0 = Date.now();

function note(line: string) {
  const secs = ((Date.now() - t0) / 1000).toFixed(0).padStart(3);
  log.push(`${secs}s ${line}`);
  console.log(`   ${secs}s ${line}`);
}

// ---------- phone prompter (mic mode): display only ----------

type Cue = {
  step?: string;
  title: string;
  say?: string;
  meaning?: string;
  hint?: string;
  /** Shown on the phone while it is not your turn, so you can get ready. */
  next?: string;
  tone?: "info" | "speak" | "ok" | "warn";
  /** Presenter-only (e.g. the countdown): never drawn on the recorded desktop. */
  presenterOnly?: boolean;
};

let currentCue: Cue = { title: "Starting…" };
const sseClients = new Set<http.ServerResponse>();
let prompter: http.Server | null = null;

const PROMPTER_HTML = `<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sutra prompter</title>
<style>
  html,body{margin:0;background:#000;color:#f4f4f4;font:18px/1.35 system-ui,sans-serif}
  main{padding:20px 18px;min-height:100vh;box-sizing:border-box;border-top:10px solid #393939}
  main.speak{border-top-color:#da1e28;background:#1a0607}
  #conn{font-size:12px;color:#6f6f6f;float:right}
  #step{font-size:14px;color:#a8a8a8;letter-spacing:.03em}
  #title{font-size:18px;color:#c6c6c6;margin-top:6px}
  #turn{margin-top:26px;font-size:16px;font-weight:700;color:#ff8389;letter-spacing:.08em}
  #say{font-size:44px;line-height:1.15;font-weight:700;color:#fff;margin-top:6px}
  #meaning{font-size:18px;color:#c6c6c6;margin-top:10px}
  #wait{margin-top:26px;font-size:16px;color:#8d8d8d;letter-spacing:.06em}
  #next{font-size:28px;line-height:1.2;color:#8d8d8d;margin-top:6px}
  #hint{font-size:16px;color:#a8a8a8;margin-top:22px}
</style></head>
<body><main id="m"><span id="conn">connecting…</span><div id="step"></div><div id="title"></div>
<div id="turn" hidden>● SAY IT NOW</div><div id="say"></div><div id="meaning"></div>
<div id="wait" hidden>WAIT · NEXT YOU'LL SAY</div><div id="next"></div><div id="hint"></div></main>
<script>
  const $=id=>document.getElementById(id);
  function show(c){
    const speak=!!c.say;
    $('m').className=speak?'speak':''; $('step').textContent=c.step||''; $('title').textContent=c.title||'';
    $('turn').hidden=!speak; $('say').textContent=speak?'“'+c.say+'”':''; $('meaning').textContent=c.meaning||'';
    $('wait').hidden=speak||!c.next; $('next').textContent=!speak&&c.next?'“'+c.next+'”':'';
    $('hint').textContent=c.hint||'';
    if(speak&&navigator.vibrate)navigator.vibrate(120);
  }
  function connect(){
    const es=new EventSource('/events');
    es.onopen=()=>$('conn').textContent='live';
    es.onmessage=e=>show(JSON.parse(e.data));
    es.onerror=()=>{$('conn').textContent='reconnecting…';};
  }
  connect();
  if(navigator.wakeLock){navigator.wakeLock.request('screen').catch(()=>{});}
</script></body></html>`;

async function startPrompter(): Promise<void> {
  if (TYPE_ALL) return;
  prompter = http.createServer((req, res) => {
    const url = new URL(req.url ?? "/", "http://localhost");
    if (url.pathname === "/events") {
      res.writeHead(200, {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        Connection: "keep-alive",
      });
      res.write(`data: ${JSON.stringify(currentCue)}\n\n`);
      sseClients.add(res);
      req.on("close", () => sseClients.delete(res));
      return;
    }
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" }).end(PROMPTER_HTML);
  });
  await new Promise<void>((resolve, reject) => {
    prompter!.once("error", reject);
    prompter!.listen(PROMPTER_PORT, "127.0.0.1", () => resolve());
  });
  // Keep the phone's connection alive through proxies/adb.
  setInterval(() => sseClients.forEach((r) => r.write(": ping\n\n")), 15_000).unref();
  console.log(`   Phone prompter: http://localhost:${PROMPTER_PORT}`);
}

async function stopPrompter() {
  sseClients.forEach((r) => r.end());
  sseClients.clear();
  await new Promise<void>((resolve) => (prompter ? prompter.close(() => resolve()) : resolve()));
}

async function cue(c: Cue) {
  currentCue = c;
  sseClients.forEach((r) => r.write(`data: ${JSON.stringify(c)}\n\n`));
  if (TYPE_ALL) {
    await drawDesktop(c);
  } else if (c.presenterOnly || !DESKTOP_CAPTIONS) {
    await hideCue();
  } else {
    // The recording only ever shows viewer captions: never the lines to say.
    await drawDesktop({ step: c.step, title: c.title, tone: c.tone === "speak" ? "info" : c.tone });
  }
}

// ---------- recording (Xbox Game Bar, Win+Alt+R) ----------

function toggleRecording(why: string) {
  if (!AUTO_RECORD) return;
  // keybd_event: Win (0x5B) + Alt (0x12) + R (0x52) down, then up in reverse order.
  const ps = [
    "Add-Type -Namespace DemoRec -Name K -MemberDefinition '[DllImport(\"user32.dll\")] public static extern void keybd_event(byte b, byte s, uint f, System.UIntPtr e);'",
    "foreach ($k in 0x5B,0x12,0x52) { [DemoRec.K]::keybd_event($k,0,0,[System.UIntPtr]::Zero) }",
    "Start-Sleep -Milliseconds 120",
    "foreach ($k in 0x52,0x12,0x5B) { [DemoRec.K]::keybd_event($k,0,2,[System.UIntPtr]::Zero) }",
  ].join("; ");
  try {
    execFileSync("powershell", ["-NoProfile", "-NonInteractive", "-Command", ps], {
      windowsHide: true,
      timeout: 15_000,
    });
    note(`recording ${why} (Win+Alt+R sent)`);
  } catch (err) {
    note(`could not send Win+Alt+R (${(err as Error).message}); press it yourself`);
  }
}

// ---------- desktop bar ----------

async function drawDesktop(c: Cue) {
  await page.evaluate((c) => {
    let bar = document.getElementById("sutra-demo-bar");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "sutra-demo-bar";
      document.body.appendChild(bar);
      document.body.style.paddingBottom = "150px";
    }
    const edge: Record<string, string> = {
      info: "#0f62fe",
      speak: "#da1e28",
      ok: "#198038",
      warn: "#f1c21b",
    };
    const esc = (s: string) =>
      s.replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[ch] as string);
    bar.setAttribute(
      "style",
      [
        "position:fixed",
        "left:0",
        "right:0",
        "bottom:0",
        "z-index:2147483647",
        "pointer-events:none",
        "background:#161616",
        "color:#f4f4f4",
        `border-top:4px solid ${edge[c.tone ?? "info"]}`,
        "padding:14px 28px 16px",
        "font:15px/1.4 'IBM Plex Sans',ui-sans-serif,system-ui,sans-serif",
        "display:flex",
        "gap:28px",
        "align-items:center",
        `min-height:${c.say || c.hint ? 120 : 84}px`,
        "box-sizing:border-box",
      ].join(";"),
    );
    const speak = c.say
      ? `<div style="flex:1;min-width:0">
           <div style="font-size:12px;color:#ff8389;letter-spacing:.04em">${c.tone === "speak" ? "● YOUR TURN · SAY" : "SAY"}</div>
           <div style="font-size:26px;font-weight:600;color:#fff;margin-top:2px">“${esc(c.say)}”</div>
           ${c.meaning ? `<div style="font-size:14px;color:#c6c6c6;margin-top:2px">${esc(c.meaning)}</div>` : ""}
         </div>`
      : "";
    bar.innerHTML = `
      <div style="${c.say ? "width:340px;flex:none" : "flex:1"}">
        ${c.step ? `<div style="font-size:12px;color:#a8a8a8;letter-spacing:.04em">${esc(c.step)}</div>` : ""}
        <div style="font-size:${c.say ? "18px" : "22px"};font-weight:600;color:#fff;margin-top:2px">${esc(c.title)}</div>
        ${c.hint ? `<div style="font-size:13px;color:#a8a8a8;margin-top:4px">${esc(c.hint)}</div>` : ""}
      </div>
      ${speak}`;
  }, c);
}

async function hideCue() {
  await page.evaluate(() => {
    document.getElementById("sutra-demo-bar")?.remove();
    document.body.style.paddingBottom = "";
  });
}

// ---------- voice helpers ----------

const userBubbles = () => page.locator('[data-testid="voice-transcript"] [data-speaker="user"]');
const agentBubbles = () => page.locator('[data-testid="voice-transcript"] [data-speaker="agent"]');
const systemBubbles = () => page.locator('[data-testid="voice-transcript"] [data-speaker="system"]');
const speakingStatus = () => page.getByText("Sutra is speaking", { exact: false });

async function waitUntil(fn: () => Promise<boolean>, timeoutMs: number, pollMs = 200) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    if (await fn().catch(() => false)) return true;
    await page.waitForTimeout(pollMs);
  }
  return false;
}

async function typeLine(line: string) {
  const input = page.getByTestId("utterance-input");
  await input.scrollIntoViewIfNeeded();
  await input.click();
  await input.pressSequentially(line, { delay: 22 });
  await page.getByTestId("send-utterance-btn").click();
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
}

/**
 * Let Sutra say its answer: wait for its voice to start (cards appear before the audio),
 * then until it stops, but never longer than capMs in total.
 */
async function letSutraTalk(capMs = TALK_CAP_MS) {
  const end = Date.now() + capMs;
  await waitUntil(async () => (await speakingStatus().count()) > 0, Math.min(3000, capMs));
  await waitUntil(async () => (await speakingStatus().count()) === 0, Math.max(0, end - Date.now()));
}

type Turn = {
  step: string;
  title: string;
  say: string;
  meaning: string;
  /** Interrupt Sutra mid-sentence with this line (barge-in). */
  bargeIn?: boolean;
  /** Don't wait for Sutra's voice afterwards (the next turn interrupts it). */
  leaveSpeaking?: boolean;
  /** Wait for this extra condition after the reply (e.g. a card). */
  until?: () => Promise<boolean>;
  untilMs?: number;
  /** The line after this one, shown on the phone while Sutra answers. */
  next?: string;
};

async function turn(t: Turn) {
  const users = await userBubbles().count();
  const agents = await agentBubbles().count();
  const systems = await systemBubbles().count();
  // Barge-in: stop Sutra's audio first so the line is spoken into silence and heard clearly.
  if (t.bargeIn && !TYPE_ALL) await page.getByTestId("barge-in-btn").click().catch(() => {});
  await cue({ step: t.step, title: t.title, say: t.say, meaning: t.meaning, tone: "speak" });
  note(`${t.step}: say "${t.say}"`);

  let spoke = false;
  if (!TYPE_ALL) {
    spoke = await waitUntil(async () => (await userBubbles().count()) > users, SPEAK_TIMEOUT_MS);
  } else {
    await page.waitForTimeout(600);
  }
  if (!spoke) {
    if (!TYPE_ALL) note(`${t.step}: not heard, typing it`);
    if (t.bargeIn) await page.getByTestId("barge-in-btn").click().catch(() => {});
    await typeLine(t.say);
  }
  // Your line is done: the phone shows what comes next while Sutra answers.
  await cue({ step: t.step, title: t.title, next: t.next, tone: "info" });

  // Sutra's text bubble only lands once it has finished speaking. A turn that the next line
  // interrupts must move on as soon as Sutra starts talking, or the interrupt comes too late.
  const replied = await waitUntil(
    async () =>
      (await agentBubbles().count()) > agents ||
      (await systemBubbles().count()) > systems ||
      (!!t.leaveSpeaking && (await speakingStatus().count()) > 0),
    REPLY_TIMEOUT_MS,
  );
  if (!replied) note(`${t.step}: no reply`);
  if (t.until) {
    const ok = await waitUntil(t.until, t.untilMs ?? REPLY_TIMEOUT_MS);
    if (!ok) note(`${t.step}: expected result NOT shown`);
  }
  if (!t.leaveSpeaking) await letSutraTalk();
}

const hasCard = async () => (await page.getByTestId("confirmation-card").count()) > 0;
const hasRfeCard = async () => {
  const card = page.getByTestId("confirmation-card");
  return (await card.count()) > 0 && /rfe|ticket|cockroach|code owner/i.test((await card.first().textContent()) ?? "");
};
/** A yes card left over from an earlier question is a bug: fail loudly, don't pass quietly. */
async function expectNoStaleCard(when: string) {
  const card = page.getByTestId("confirmation-card");
  const gone = await waitUntil(async () => (await card.count()) === 0, 5000);
  if (!gone) {
    const text = ((await card.first().textContent()) ?? "").slice(0, 120);
    note(`BUG: a yes card is still waiting ${when}: "${text}"`);
  }
  expect(gone, `stale yes card ${when}`).toBe(true);
}

/** Sutra's reply texts (without the sources) since the user's last line. */
async function answersSinceLastUser(): Promise<string[]> {
  return page.evaluate(() => {
    const items = Array.from(
      document.querySelectorAll('[data-testid="voice-transcript"] [data-speaker]'),
    );
    let lastUser = -1;
    items.forEach((el, i) => {
      if (el.getAttribute("data-speaker") === "user") lastUser = i;
    });
    return items
      .slice(lastUser + 1)
      .filter((el) => el.getAttribute("data-speaker") === "agent")
      .map((el) => el.querySelector("p.whitespace-pre-wrap")?.textContent ?? "");
  });
}
const isRealAcmeAnswer = (text: string) =>
  /acme|chalega|support|v3\.\d|scram/i.test(text) && !/waiting|moment|ek second|ruk(o|iye)/i.test(text);

const hasBrief = async () => (await page.getByTestId("generated-brief-link").count()) > 0;

async function setMic(on: boolean) {
  if (TYPE_ALL) return;
  const btn = page.getByRole("button", { name: /microphone/i });
  const pressed = (await btn.getAttribute("aria-pressed")) === "true";
  if (pressed !== on) {
    await btn.click();
    // Give the mic stream a moment to start before asking for a line.
    if (on) await page.waitForTimeout(1200);
  }
}

async function selectRole(role: string) {
  // The page restores the saved role once it has loaded, which can undo an early pick.
  const selector = page.getByTestId("role-selector");
  await expect(selector).toBeVisible({ timeout: 20_000 });
  for (let attempt = 0; attempt < 12; attempt++) {
    if ((await selector.inputValue()) !== role) await selector.selectOption(role);
    await page.waitForTimeout(400);
    if ((await selector.inputValue()) === role) return;
  }
  note(`role ${role} did not stick`);
}

async function waitConnected() {
  await expect(page.getByTestId("connection-status")).toHaveAttribute("data-state", "connected", {
    timeout: 30_000,
  });
}

// ---------- the demo ----------

test.describe.configure({ mode: "serial" });

test("Sutra demo", async ({ page: p, context }) => {
  page = p;
  if (!TYPE_ALL) {
    // The recording must not show the lines to say: hide the app's "Try these" script panel
    // (the phone prompter replaces it) and let the call use the full width.
    await context.addInitScript(() => {
      const css = `
        aside:has([data-testid="guided-script"]) { display: none !important; }
        main:has(> aside [data-testid="guided-script"]) {
          grid-template-columns: minmax(0, 1fr) !important;
          max-width: 64rem !important;
        }`;
      const add = () => {
        const style = document.createElement("style");
        style.dataset.demo = "hide-script";
        style.textContent = css;
        document.head.appendChild(style);
      };
      if (document.head) add();
      else document.addEventListener("DOMContentLoaded", add);
    });
  }
  await startPrompter();

  // Warm up before recording: load both pages once so nothing is cold on camera.
  await page.goto("/voice");
  await waitConnected().catch(() => note("voice page slow to connect during warm-up"));
  await page.goto("/");
  await expect(page.getByRole("link", { name: /Start the call/i })).toBeVisible({ timeout: 30_000 });

  // Countdown on the phone only, then recording starts by itself.
  const first = "PG 16 md5_tls rotation chalega?";
  if (!TYPE_ALL) {
    for (let s = 5; s > 0; s--) {
      await cue({
        title: `Recording starts in ${s}…`,
        hint: AUTO_RECORD ? "Headphones on. Nothing to press." : "Press Win+Alt+R now.",
        next: first,
        presenterOnly: true,
      });
      await page.waitForTimeout(1000);
    }
    await page.bringToFront();
    toggleRecording("started");
    await page.waitForTimeout(800);
  }
  t0 = Date.now();
  note("start");

  // 1. Landing page
  await cue({
    step: "1 / 6 · The problem",
    title: "Docs lag the code. On a customer call, engineers can't read the source, so they escalate.",
    next: first,
  });
  await page.waitForTimeout(3500);
  await page.getByRole("link", { name: /Start the call/i }).click();

  // 2. Voice call
  await waitConnected();
  await expect(page.getByTestId("voice-mode-badge"))
    .toHaveText(/Gemini Live/, { timeout: 10_000 })
    .catch(() => note("Gemini Live not reported; continuing with the text engine"));
  note(`voice mode: ${(await page.getByTestId("voice-mode-badge").textContent()) ?? ""}`);
  await setMic(true);

  await turn({
    step: "2 / 6 · Ask",
    title: "A support engineer on a FinBank call asks, in Hinglish, if rotation will work.",
    say: first,
    meaning: "Will password rotation work on PostgreSQL 16 with MD5 over TLS?",
    leaveSpeaking: true,
    next: "Ruko—auth scram-sha-256 hai!",
  });
  // Cut in once Sutra is a couple of seconds into its answer.
  await waitUntil(async () => (await speakingStatus().count()) > 0, 5000);
  await page.waitForTimeout(2000);
  await turn({
    step: "2 / 6 · Interrupt",
    title: "Cut in mid-answer and correct it.",
    say: "Ruko—auth scram-sha-256 hai!",
    meaning: "Stop, they actually use SCRAM-SHA-256.",
    bargeIn: true,
    until: hasCard,
    untilMs: 15_000,
    next: "Haan bhej do",
  });
  // Gemini Live sometimes asks "stage karun?" without filing the proposal, so no card appears.
  if (!(await hasCard())) {
    note("no go-ahead card; asking Sutra to propose the upgrade");
    await turn({
      step: "2 / 6 · Ask for the upgrade",
      title: "Ask Sutra to stage the upgrade.",
      say: "v3.9 stage karo",
      meaning: "Stage v3.9.",
      until: hasCard,
      untilMs: 15_000,
      next: "Haan bhej do",
    });
  }
  await page.getByTestId("confirmation-card").scrollIntoViewIfNeeded().catch(() => {});

  // 3. Check and edit the client brief before anyone says yes.
  if ((await page.getByTestId("brief-edit").count()) > 0) {
    await cue({
      step: "3 / 6 · Check before sending",
      title: "SCRAM needs v3.9 and FinBank runs v3.8. The card shows the email before it's sent.",
      next: "Haan bhej do",
    });
    await page.waitForTimeout(1500);
    await page.getByTestId("brief-edit").click();
    const lastPoint = page.locator('[data-testid^="brief-point-"]').last();
    await expect(lastPoint).toBeVisible({ timeout: 10_000 });
    await lastPoint.click();
    await lastPoint.press("End");
    await lastPoint.pressSequentially(" Cutover planned for Friday.", { delay: 25 });
    await page.getByTestId("brief-save").click();
    const saved = await waitUntil(
      async () =>
        (await page.getByTestId("brief-points").count()) > 0 &&
        /Friday/.test((await page.getByTestId("brief-points").textContent()) ?? ""),
      10_000,
    );
    note(`brief edit ${saved ? "saved" : "NOT saved"}`);
    await letSutraTalk(4000);
  }

  await turn({
    step: "3 / 6 · Approve by voice",
    title: "Nothing happens until the engineer says yes.",
    say: "Haan bhej do",
    meaning: "Yes, send it.",
    until: hasBrief,
    untilMs: 15_000,
    next: "CockroachDB 24 kerberos_fips rotation FinBank pe milega?",
  });
  // If Sutra only now filed the proposal, it reads it back and needs a second yes.
  if (!(await hasBrief()) && (await hasCard())) {
    note("Sutra read the action back; confirming again");
    await turn({
      step: "3 / 6 · Confirm",
      title: "Sutra read the action back. Confirm it.",
      say: "Haan bhej do",
      meaning: "Yes, send it.",
      until: hasBrief,
      untilMs: 15_000,
      next: "CockroachDB 24 kerberos_fips rotation FinBank pe milega?",
    });
  }
  const briefLink = page.getByTestId("generated-brief-link");
  if (await briefLink.count()) {
    await briefLink.scrollIntoViewIfNeeded().catch(() => {});
    await cue({
      step: "3 / 6 · Done",
      title: "v3.9 staged. The edited brief is emailed, with no source code in it.",
      tone: "ok",
      next: "CockroachDB 24 kerberos_fips rotation FinBank pe milega?",
    });
    await page.waitForTimeout(2500);
  }

  // 4. Something Sutra can't verify
  await turn({
    step: "4 / 6 · Unknown territory",
    title: "Ask about something with no evidence either way.",
    say: "CockroachDB 24 kerberos_fips rotation FinBank pe milega?",
    meaning: "Can FinBank get Kerberos FIPS rotation on CockroachDB 24?",
    until: hasRfeCard,
    untilMs: 12_000,
  });
  if (!(await hasRfeCard())) {
    note("no RFE card; asking Sutra to propose the RFE");
    await turn({
      step: "4 / 6 · Ask for an RFE",
      title: "Ask Sutra to raise it with the code owner.",
      say: "Code owner ke liye RFE file karo",
      meaning: "File a feature request for the code owner.",
      until: hasRfeCard,
      untilMs: 12_000,
    });
  }
  await cue({
    step: "4 / 6 · No guessing",
    title: "No code or release note covers this, so Sutra won't guess. It offers an RFE to the code owner.",
    tone: "ok",
    next: "Nahi",
  });
  await page.waitForTimeout(2000);
  await turn({
    step: "4 / 6 · Decline",
    title: "Say no: nothing is filed.",
    say: "Nahi",
    meaning: "No.",
    until: async () => !(await hasCard()),
    untilMs: 10_000,
    next: "PG 16 scram-sha-256 rotation AcmeBank pe chalega?",
  });
  await expectNoStaleCard("after saying Nahi");

  // 5. Same question, developer view
  await setMic(false);
  await cue({
    step: "5 / 6 · Who is asking matters",
    title: "Same question as a core developer, now with the source file and line.",
    next: "PG 16 scram-sha-256 rotation AcmeBank pe chalega?",
  });
  await selectRole("core_dev");
  await waitConnected();
  // The new session dropped the unanswered RFE; its card must be gone, not waiting for a yes.
  await expectNoStaleCard("after switching to core developer");
  await setMic(true);
  await turn({
    step: "5 / 6 · Developer view",
    title: "Ask the SCRAM question for another customer.",
    say: "PG 16 scram-sha-256 rotation AcmeBank pe chalega?",
    meaning: "Will SCRAM-SHA-256 rotation work for AcmeBank?",
    // Wait for the real answer, not a filler line ("Still waiting on that result.").
    until: async () =>
      (await page.getByTestId("dev-provenance").count()) > 0 &&
      (await answersSinceLastUser()).some(isRealAcmeAnswer),
    untilMs: 20_000,
  });
  await expectNoStaleCard("after the AcmeBank answer");
  const acmeAnswers = await answersSinceLastUser();
  const realAnswer = acmeAnswers.some(isRealAcmeAnswer);
  if (!realAnswer) note(`BUG: no real AcmeBank answer, Sutra said: ${JSON.stringify(acmeAnswers)}`);
  expect(realAnswer, "Sutra answered the AcmeBank question").toBe(true);
  // The developer file:line must sit on the answer to this question, not an older bubble.
  const onAnswer = await page.evaluate(() => {
    const items = Array.from(
      document.querySelectorAll('[data-testid="voice-transcript"] [data-speaker]'),
    );
    let lastUser = -1;
    items.forEach((el, i) => {
      if (el.getAttribute("data-speaker") === "user") lastUser = i;
    });
    const answers = items.slice(lastUser + 1).filter((el) => el.getAttribute("data-speaker") === "agent");
    return answers.some((el) => el.querySelector('[data-testid="dev-provenance"]') !== null);
  });
  if (!onAnswer) note("BUG: the developer file:line is not on the AcmeBank answer");
  expect(onAnswer, "dev provenance on the AcmeBank answer").toBe(true);
  await page.getByTestId("dev-provenance").last().scrollIntoViewIfNeeded().catch(() => {});
  await cue({
    step: "5 / 6 · Source code (developers only)",
    title: "Real openbao/openbao file and line numbers. Support engineers never see these.",
    tone: "ok",
  });
  await page.waitForTimeout(3000);
  await setMic(false);

  // Keep what Sutra said in the log, to check its language after the take.
  const said = await agentBubbles().allTextContents().catch(() => [] as string[]);
  note(`Sutra said:\n${said.map((s) => `        - ${s.trim()}`).join("\n")}`);

  // 6. Console: real merged PR
  await page.goto("/console");
  await selectRole("core_dev");
  await cue({
    step: "6 / 6 · Docs that drift from the code",
    title: "Re-checking a real merged openbao PR: #1923 added Valkey connection_url without docs.",
  });
  const select = page.getByTestId("real-pr-select");
  await expect(select).toBeVisible({ timeout: 20_000 });
  await select.scrollIntoViewIfNeeded();
  const sha = await select.locator("option", { hasText: "#1923" }).getAttribute("value");
  if (sha) await select.selectOption(sha);
  await page.waitForTimeout(1200);
  await page.getByTestId("replay-real-pr-btn").click();
  const result = page.getByTestId("replay-result");
  await expect(result).toBeVisible({ timeout: 30_000 });
  note(`replay verdict: ${await result.getAttribute("data-verdict")}`);
  await cue({
    step: "6 / 6 · Caught",
    title: "Sutra flags it, matching the human label. A developer can fix the doc here.",
    tone: "ok",
  });
  await page.waitForTimeout(2500);
  const card = page.locator('[data-testid^="drift-card-"]', { hasText: "valkey-connector" }).first();
  if (await card.count()) {
    await card.scrollIntoViewIfNeeded();
    await page.waitForTimeout(1000);
    const fix = card.locator('[data-testid^="fix-drift-"]');
    if (await fix.count()) await fix.click();
    await page.waitForTimeout(1500);
  }

  // End card
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
  await cue({
    title: "Sutra answers from the code, by voice, in Hinglish. Nothing changes until you say yes.",
    tone: "ok",
  });
  await page.waitForTimeout(3500);
  note("done");
  if (!TYPE_ALL) {
    toggleRecording("stopped");
    await cue({ title: "Done. Recording stopped.", hint: "The video is in Videos\\Captures.", presenterOnly: true });
    await page.waitForTimeout(1500);
  }
  await hideCue();
  await stopPrompter();
  console.log("\nDemo log:\n" + log.join("\n"));
});
