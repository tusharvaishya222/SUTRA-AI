/**
 * Sutra demo-video runner (not part of the test suite). Target length: about 2 minutes.
 * Scenes and lines follow docs/10-DEMO-VIDEO-2MIN-DRAFT.md (cases 1, 3, 6, 8 and 10 of the
 * 13 Dec mic validation in docs/09-LIVE-MIC-10-CASES.md).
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
import { execFileSync, spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import http from "node:http";
import { expect, test, type Page } from "@playwright/test";

const TYPE_ALL = process.env.DEMO_TYPE === "1";
const REHEARSE = process.env.DEMO_REHEARSE === "1";
const PHONE_PROMPTER = !TYPE_ALL || REHEARSE;
/** Shortest time to listen for a spoken line before the phone asks for it again. */
const SPEAK_TIMEOUT_MS = Number(process.env.DEMO_SPEAK_TIMEOUT_MS ?? 9_000);
const REPLY_TIMEOUT_MS = 25_000;
/** Let Sutra talk at most this long after its answer is on screen before moving on. */
const TALK_CAP_MS = 6_000;
const PROMPTER_PORT = Number(process.env.DEMO_PROMPTER_PORT ?? 8765);
const DESKTOP_CAPTIONS = process.env.DEMO_CAPTIONS !== "0";
const AUTO_RECORD = !TYPE_ALL && process.env.DEMO_AUTO_RECORD !== "0" && process.platform === "win32";

const JIRA_URL = process.env.DEMO_JIRA_URL?.trim().replace(/\/+$/, "") ?? "";
const TOTAL_SCENES = JIRA_URL ? 8 : 7;
const step = (n: number, label: string) => `${n} / ${TOTAL_SCENES} · ${label}`;

let page: Page;
const log: string[] = [];
let t0 = Date.now();

function note(line: string) {
  const secs = ((Date.now() - t0) / 1000).toFixed(0).padStart(3);
  log.push(`${secs}s ${line}`);
  console.log(`   ${secs}s ${line}`);
}

/** Chrome on this machine: the user's own install, never another browser. */
function findChrome(): string | null {
  const roots = [process.env["ProgramFiles"], process.env["ProgramFiles(x86)"], process.env["LOCALAPPDATA"]];
  for (const root of roots) {
    if (!root) continue;
    const exe = join(root, "Google", "Chrome", "Application", "chrome.exe");
    if (existsSync(exe)) return exe;
  }
  return null;
}

/**
 * Opens a Jira page in the user's own Chrome, in the profile it last used (signed in there).
 * The first page gets a separate new normal window; later pages open as tabs in that window,
 * the profile's most recently opened one. The Playwright window and the user's existing
 * windows are left as they are. Chrome only: if it isn't installed, the scene goes on without it.
 */
let jiraWindowOpened = false;
function openInUserChrome(url: string) {
  const chrome = process.platform === "win32" ? findChrome() : null;
  if (!chrome) {
    note("Jira: Chrome not found (Windows Chrome only); continuing");
    return;
  }
  try {
    const args = jiraWindowOpened ? [url] : ["--new-window", url];
    // No --user-data-dir: this reaches the user's running Chrome, not Playwright's. Detached
    // with no timeout: if Chrome wasn't running, this process becomes the user's browser.
    const child = spawn(chrome, args, { detached: true, stdio: "ignore" });
    child.on("error", () => note("Jira: could not open Chrome; continuing"));
    child.unref();
    note(`Jira: opened ${jiraWindowOpened ? "a tab in the Jira window" : "a new Chrome window"}`);
    jiraWindowOpened = true;
  } catch {
    note("Jira: could not open Chrome; continuing");
  }
}

async function paceAt(seconds: number) {
  if (!PHONE_PROMPTER) return;
  const remaining = t0 + seconds * 1000 - Date.now();
  if (remaining > 0) await page.waitForTimeout(remaining);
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
  if (!PHONE_PROMPTER) return;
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

async function cue(c: Cue, target = page) {
  currentCue = c;
  sseClients.forEach((r) => r.write(`data: ${JSON.stringify(c)}\n\n`));
  if (target === page && TYPE_ALL && !c.presenterOnly) {
    await drawDesktop(c, target);
  } else if (c.presenterOnly || !DESKTOP_CAPTIONS) {
    await hideCue(target);
  } else {
    // The recording only ever shows viewer captions: never the lines to say.
    await drawDesktop({ step: c.step, title: c.title, tone: c.tone === "speak" ? "info" : c.tone }, target);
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

async function drawDesktop(c: Cue, target: Page) {
  await target.evaluate((c) => {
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

async function hideCue(target = page) {
  await target.evaluate(() => {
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

/**
 * Waits until the presenter has had time to say the line and it has reached Sutra.
 * The cue never moves on before the line could have been read out (about 2.5 words a
 * second), whatever else happens on the page. After that, the line counts as heard when the
 * caller's transcript lands, Sutra starts a new reply, or a new bubble appears. Gemini Live
 * posts the caller's transcript only at turn end, so the transcript alone can't be the signal.
 * If the line really wasn't heard, the phone asks for it again: the runner never types.
 */
async function waitForVoice(t: Turn, users: number, agents: number, systems: number) {
  const words = t.say.trim().split(/\s+/).length;
  const readMs = 800 + words * 400;
  const windowMs = Math.max(SPEAK_TIMEOUT_MS, readMs + 6000);
  let started = Date.now();
  let sawQuiet = false;
  let signal = "";
  const heard = async () => {
    const speaking = (await speakingStatus().count()) > 0;
    if (!speaking) sawQuiet = true;
    if (Date.now() - started < readMs) return false;
    if ((await userBubbles().count()) > users) signal = "your transcript";
    else if ((await agentBubbles().count()) > agents) signal = "a Sutra bubble";
    else if ((await systemBubbles().count()) > systems) signal = "a system bubble";
    else if (speaking && sawQuiet) signal = "Sutra started speaking";
    return signal !== "";
  };
  for (let attempt = 1; attempt <= 4; attempt++) {
    started = Date.now(); // each attempt gets the full reading time again
    if (await waitUntil(heard, windowMs)) {
      note(`${t.step}: heard (${signal}) after ${((Date.now() - started) / 1000).toFixed(1)} s`);
      return;
    }
    note(`${t.step}: not heard yet, asking again (${attempt})`);
    await cue({ step: t.step, title: "Not heard yet. Say it again.", say: t.say, meaning: t.meaning, tone: "speak" });
  }
  note(`${t.step}: still not heard; moving on without typing`);
}

/**
 * Waits for an expected result (a card, a version in the answer), but stops waiting once
 * Sutra has been quiet for QUIET_MS with nothing new on screen: the result is not coming, and
 * holding longer is dead air on the recording (13 Dec recording: 28-32 s of silence).
 */
const QUIET_MS = 3500;
async function waitUntilOrQuiet(fn: () => Promise<boolean>, timeoutMs: number) {
  const end = Date.now() + timeoutMs;
  // The quiet timer starts only once Sutra has started speaking: thinking and tool calls
  // before its voice starts never count as silence.
  let spoken = false;
  let lastActivity = Date.now();
  let bubbles = (await agentBubbles().count()) + (await systemBubbles().count());
  while (Date.now() < end) {
    if (await fn()) return true;
    const speaking = (await speakingStatus().count()) > 0;
    const now = (await agentBubbles().count()) + (await systemBubbles().count());
    if (speaking) spoken = true;
    if (now !== bubbles || speaking) {
      bubbles = now;
      lastActivity = Date.now();
    } else if (spoken && Date.now() - lastActivity >= QUIET_MS) {
      return fn();
    }
    await page.waitForTimeout(200);
  }
  return fn();
}

async function turn(t: Turn) {
  const users = await userBubbles().count();
  const agents = await agentBubbles().count();
  const systems = await systemBubbles().count();
  // Barge-in: stop Sutra's audio first so the line is spoken into silence and heard clearly.
  if (t.bargeIn && PHONE_PROMPTER) await page.getByTestId("barge-in-btn").click().catch(() => {});
  await cue({ step: t.step, title: t.title, say: t.say, meaning: t.meaning, tone: "speak" });
  note(`${t.step}: say "${t.say}"`);

  if (!TYPE_ALL) {
    // Mic mode: the presenter's voice is the only input. Nothing is typed, ever.
    await waitForVoice(t, users, agents, systems);
  } else {
    const speakingMs = Math.min(SPEAK_TIMEOUT_MS, 750 + t.say.trim().split(/\s+/).length * 350);
    await page.waitForTimeout(REHEARSE ? speakingMs : 600);
    if (t.bargeIn && !PHONE_PROMPTER) await page.getByTestId("barge-in-btn").click().catch(() => {});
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
      (!!t.leaveSpeaking && (await page.getByTestId("ttfa-badge").isVisible())),
    REPLY_TIMEOUT_MS,
  );
  if (!replied) note(`${t.step}: no reply`);
  if (t.until) {
    const ok = await waitUntilOrQuiet(t.until, t.untilMs ?? REPLY_TIMEOUT_MS);
    if (!ok) note(`${t.step}: expected result NOT shown`);
  }
  if (!t.leaveSpeaking) await letSutraTalk();
}

const hasCard = async () => (await page.getByTestId("confirmation-card").count()) > 0;
const hasRfeCard = async () => {
  const card = page.getByTestId("confirmation-card");
  return (await card.count()) > 0 && /rfe|ticket|request|code owner/i.test((await card.first().textContent()) ?? "");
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
const unverifiedWording =
  /unverified|not verified|(?:verify|verified|confirm) nah[ií]|can(?:not|[’']t) (?:verify|confirm)|no (?:matching )?evidence|evidence (?:nahi|नहीं) mil|na code hai na release note|पुष्टि नहीं/i;
const unsupportedWording = /\b(?:unsupported|not supported|support nahi hai|support nahi karta)\b/i;

function hasAgentEngineProof() {
  const path = process.env.DEMO_AGENT_ENGINE_PROOF;
  if (!path) return false;
  const report = readFileSync(path, "utf8");
  for (const verdict of ["provenance", "no_provenance", "refused"]) {
    expect(report, `Agent Engine smoke evidence for ${verdict}`).toContain(`expected ${verdict}: PASS`);
  }
  expect(report).toMatch(/^ALL PASS\s*$/m);
  return true;
}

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
  const hasEngineProof = hasAgentEngineProof();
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

  // Countdown on the phone only, then recording starts by itself.
  // Scenes and lines follow docs/10-DEMO-VIDEO-2MIN-DRAFT.md: functional support-desk wording,
  // each line as it passed on the 13 Dec mic runs (docs/09-LIVE-MIC-10-CASES.md).
  const first =
    "FinBank ke DBA team ne Postgres 16 pe password security tight kar di hai, SCRAM wala setting on kiya hai. Kya hum ab bhi unke database passwords automatically change kar payenge?";
  const cutIn = "Ruko, bas itna batao: FinBank abhi kis version pe hai aur unhe kaunsa chahiye?";
  const stageIt = "Theek hai, FinBank staging pe upgrade daal do.";
  const yes1 = "Haan, kar do.";
  const oracle =
    "FinBank ke Oracle mein kuch accounts ke passwords vault se match nahi kar rahe, ye unke pluggable databases pe hai. Kya hum unhe automatically wapas sync kar sakte hain?";
  // Sutra often puts up the Oracle card in its first answer. Then the line to say is "Nahi".
  // Never say "…stage karo" while a card is up: it counts as a yes (13 Dec typed run 3).
  const oracleStage = "FinBank ke liye iska upgrade stage karne ka proposal do.";
  const no3 = "Nahi, pehle customer se baat karta hoon.";
  const influx =
    "AcmeBank ke monitoring wale InfluxDB ke access tokens hum har mahine automatically badal sakte hain kya?";
  const influxYes = /v?3\.9|already|pehle se|supported version|support(?:ed)? hai|kiye ja sakte|ho sakt/i;
  const mongo =
    "FinBank ki ek nayi team MongoDB 7 laa rahi hai. Unke database passwords bhi hum manage kar payenge?";
  const yesRfe = "Haan, code owner ko request bhej do.";
  const devAsk =
    "Main core team se hoon. FinBank wala Postgres SCRAM rotation issue code mein kahan fix hua hai?";
  const closing =
    "Sutra runs on Gemini Live, with an ADK agent deployed on Vertex AI Agent Engine. Jira, staging and mail are mock services, so every action is safe to replay. Barge-in stops the voice in about 80 milliseconds.";

  /** A line the presenter narrates with the mic off: shown on the phone, never typed. */
  async function voiceOver(step: string, title: string, text: string, ms: number, target = page) {
    await cue({ step, title, say: text, meaning: "Voice-over: the mic is off, Sutra doesn't hear this." }, target);
    note(`${step}: voice-over`);
    await target.waitForTimeout(ms);
  }
  const systemSaid = async (re: RegExp) =>
    (await systemBubbles().allTextContents().catch(() => [] as string[])).some((t) => re.test(t));
  const done = async () => systemSaid(/Upgrade staged and brief emailed|^Done\.$/);
  const answer = async () => (await answersSinceLastUser()).join(" ");

  // Before recording: one throwaway question so the first recorded turn isn't the cold one
  // (13 Dec mic run 4: the first tool call took 3.1 s and the cut-in came too late). It is
  // typed on the warm-up page, which is left before recording starts.
  await page.goto("/voice");
  await waitConnected().catch(() => note("voice page slow to connect during warm-up"));
  const warmAgents = await agentBubbles().count();
  await typeLine("IndusPay ke paas kaunsa pg-connector hai?");
  await waitUntil(async () => (await agentBubbles().count()) > warmAgents, REPLY_TIMEOUT_MS);
  await letSutraTalk(4000);
  await page.goto("/");
  await expect(page.getByRole("link", { name: /Start the call/i })).toBeVisible({ timeout: 30_000 });

  if (PHONE_PROMPTER) {
    for (let s = 5; s > 0; s--) {
      await cue({
        title: `${REHEARSE ? "Rehearsal" : "Recording"} starts in ${s}…`,
        hint: REHEARSE ? "Practice each red cue. The runner will type your line." : (
          JIRA_URL ? "Start your full-screen recorder when the countdown ends."
            : AUTO_RECORD ? "Headphones on. Nothing to press." : "Press Win+Alt+R now."
        ),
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

  // Scene 1: the landing page for a moment, no voice-over, then the call opens.
  await cue({ step: step(1, "The question"), title: "Ask what the product supports. Get the answer from the code.", next: first });
  note(`${step(1, "The question")}: landing page`);
  await page.waitForTimeout(PHONE_PROMPTER ? 2500 : 1000);
  await page.getByRole("link", { name: /Start the call/i }).click();
  await waitConnected();
  await expect(page.getByTestId("voice-mode-badge")).toHaveText(/Gemini Live/, { timeout: 10_000 });
  note(`voice mode: ${(await page.getByTestId("voice-mode-badge").textContent()) ?? ""}`);
  await setMic(true);

  // Scene 2 (0:08–0:40), case 1: FinBank Postgres 16 with SCRAM. Cut in, stage, "Haan".
  await turn({
    step: step(2, "Ask"),
    title: "A support engineer on a FinBank call asks, in Hinglish, if password rotation still works.",
    say: first,
    meaning: "FinBank turned on SCRAM on Postgres 16. Can we still rotate their passwords?",
    leaveSpeaking: true,
    next: cutIn,
  });
  await expect(page.getByTestId("ttfa-badge")).toBeVisible();
  await turn({
    step: step(2, "Cut in"),
    title: "Cut in mid-answer: just the versions, please.",
    say: cutIn,
    meaning: "Stop. Which version is FinBank on, and which do they need?",
    bargeIn: true,
    until: async () => /v?3\.8/.test(await answer()) && /v?3\.9/.test(await answer()),
    untilMs: 15_000,
    next: stageIt,
  });
  const versions = await answer();
  expect.soft(versions, "FinBank's installed and required versions").toMatch(/v?3\.8[\s\S]*v?3\.9|v?3\.9[\s\S]*v?3\.8/);
  const stopMetric = page.getByTestId("barge-in-badge");
  if (await stopMetric.isVisible().catch(() => false)) {
    const stopped = (await stopMetric.textContent())?.trim() ?? "";
    note(stopped);
    await cue({ step: step(2, "Barge-in"), title: `${stopped}. FinBank runs v3.8; SCRAM needs v3.9.`, next: stageIt });
    await page.waitForTimeout(1200);
  }
  await expect.soft(page.getByTestId("proof-pill").last()).toContainText("PAM-4821");
  await turn({
    step: step(2, "Stage it"),
    title: "Ask for the upgrade on FinBank's staging.",
    say: stageIt,
    meaning: "OK, put the upgrade on FinBank's staging.",
    until: hasCard,
    untilMs: 20_000,
    next: yes1,
  });
  if (!(await hasCard())) {
    note("no go-ahead card; asking once more in plain words");
    await turn({
      step: step(2, "Stage it"),
      title: "Ask for the upgrade on FinBank's staging.",
      say: "v3.9 FinBank staging pe stage karo.",
      meaning: "Stage v3.9 on FinBank's staging.",
      until: hasCard,
      untilMs: 20_000,
      next: yes1,
    });
  }
  await page.getByTestId("confirmation-card").scrollIntoViewIfNeeded().catch(() => {});
  // The client brief is English (the engineer edits and emails it); show one edit.
  if ((await page.getByTestId("brief-edit").count()) > 0) {
    await cue({
      step: step(2, "Check before sending"),
      title: "The card shows the English client brief before anything is sent. The engineer can edit it.",
      next: yes1,
    });
    await page.getByTestId("brief-edit").click();
    const lastPoint = page.locator('[data-testid^="brief-point-"]').last();
    await expect(lastPoint).toBeVisible({ timeout: 10_000 });
    await lastPoint.click();
    await lastPoint.press("End");
    await lastPoint.pressSequentially(" Cutover planned for Friday.", { delay: 25 });
    await page.getByTestId("brief-save").click();
    const saved = await waitUntil(
      async () => /Friday/.test((await page.getByTestId("brief-points").textContent().catch(() => "")) ?? ""),
      10_000,
    );
    note(`brief edit ${saved ? "saved" : "NOT saved"}`);
    expect.soft(saved, "The brief includes the saved edit").toBe(true);
    await letSutraTalk(4000);
  }
  await turn({
    step: step(2, "Approve by voice"),
    title: "Nothing runs until the engineer says yes.",
    say: yes1,
    meaning: "Yes, do it.",
    until: done,
    untilMs: 15_000,
    next: oracle,
  });
  if (!(await done()) && (await hasCard())) {
    note("Sutra read the action back; confirming again");
    await turn({
      step: step(2, "Confirm"),
      title: "Sutra read the action back. Confirm it.",
      say: yes1,
      meaning: "Yes, do it.",
      until: done,
      untilMs: 15_000,
      next: oracle,
    });
  }
  expect.soft(await done(), "FinBank's v3.9 upgrade is staged after the yes").toBe(true);
  await cue({ step: step(2, "Staged"), title: "Staged on FinBank's staging, only after the spoken yes.", tone: "ok", next: oracle });
  await page.waitForTimeout(1500);

  // Scene 3 (0:40–0:55), case 3: Oracle pluggable databases. "Nahi" cancels.
  await paceAt(40);
  await turn({
    step: step(3, "Ask"),
    title: "Oracle passwords out of sync with the vault, on pluggable databases.",
    say: oracle,
    meaning: "Some Oracle accounts no longer match the vault (pluggable DBs). Can we re-sync them automatically?",
    until: hasCard,
    untilMs: 20_000,
    next: no3,
  });
  expect.soft(await answer(), "Oracle answer names v3.9").toMatch(/v?3\.9/);
  if (!(await hasCard())) {
    note("no Oracle card with the answer; asking for the proposal");
    await turn({
      step: step(3, "Propose"),
      title: "Ask for an upgrade proposal.",
      say: oracleStage,
      meaning: "Propose staging the upgrade for FinBank.",
      until: hasCard,
      untilMs: 20_000,
      next: no3,
    });
  }
  if (!(await hasCard())) {
    // Safe only now: with no card pending there is nothing for this line to approve.
    note("still no Oracle card; asking once more in plain words");
    await turn({
      step: step(3, "Propose"),
      title: "Ask to stage the upgrade.",
      say: "Oracle connector v3.9 FinBank staging pe stage karo.",
      meaning: "Stage Oracle connector v3.9 on FinBank's staging.",
      until: hasCard,
      untilMs: 20_000,
      next: no3,
    });
  }
  await turn({
    step: step(3, "Decline"),
    title: "Say no: nothing changes.",
    say: no3,
    meaning: "No, I'll talk to the customer first.",
    until: async () => !(await hasCard()),
    untilMs: 12_000,
    next: influx,
  });
  await expectNoStaleCard("after saying Nahi");
  await expect.soft(systemBubbles().getByText("Cancelled. Nothing changed.")).toBeVisible();

  // Scene 4 (0:55–1:05), case 6: a plain yes. Not every answer is an upgrade.
  await paceAt(55);
  await turn({
    step: step(4, "A plain yes"),
    title: "Not every answer is an upgrade.",
    say: influx,
    meaning: "Can we rotate AcmeBank's InfluxDB monitoring tokens every month?",
    until: async () => influxYes.test(await answer()),
    untilMs: 20_000,
    next: mongo,
  });
  // A yes either names v3.9 or says their installed version already supports it.
  expect.soft(await answer(), "AcmeBank's InfluxDB answer is a yes").toMatch(influxYes);

  // Scene 5 (1:05–1:25), case 8: MongoDB 7. No guess; an RFE to the code owner.
  await paceAt(65);
  await turn({
    step: step(5, "No guessing"),
    title: "A product with no evidence either way.",
    say: mongo,
    meaning: "A new FinBank team is bringing MongoDB 7. Can we manage those passwords too?",
    until: async () => (await hasRfeCard()) && unverifiedWording.test(await answer()),
    untilMs: 25_000,
    next: yesRfe,
  });
  if (!(await hasRfeCard())) {
    note("no RFE card; asking for one");
    await turn({
      step: step(5, "Ask for an RFE"),
      title: "Ask Sutra to raise it with the code owner.",
      say: "Code owner ke liye request file karo.",
      meaning: "File a request for the code owner.",
      until: hasRfeCard,
      untilMs: 15_000,
      next: yesRfe,
    });
  }
  const unknownAnswer = await answer();
  expect.soft(unknownAnswer, "MongoDB 7 is described as unverified").toMatch(unverifiedWording);
  expect.soft(unknownAnswer, "Missing evidence is never called unsupported").not.toMatch(unsupportedWording);
  await turn({
    step: step(5, "Raise it"),
    title: "Sutra couldn't verify support, so it raises an RFE with the code owner.",
    say: yesRfe,
    meaning: "Yes, send the request to the code owner.",
    until: () => systemSaid(/RFE filed/),
    untilMs: 15_000,
    next: devAsk,
  });
  if (!(await systemSaid(/RFE filed/)) && (await hasRfeCard())) {
    note("Sutra read the RFE back; confirming again");
    await turn({
      step: step(5, "Confirm"),
      title: "Sutra read the request back. Confirm it.",
      say: yesRfe,
      meaning: "Yes, send it.",
      until: () => systemSaid(/RFE filed/),
      untilMs: 15_000,
      next: devAsk,
    });
  }
  expect.soft(await systemSaid(/RFE filed/), "An RFE is filed in the mock Jira").toBe(true);

  // Scene 6 (1:25–1:45), case 10: a core developer hears and sees file:line.
  await paceAt(85);
  await setMic(false);
  await cue({ step: step(6, "Role"), title: "Switch to a core developer.", next: devAsk });
  await selectRole("core_dev");
  await page.waitForTimeout(1500); // the role change reopens the Live session
  await waitConnected();
  await setMic(true);
  await turn({
    step: step(6, "Where in the code"),
    title: "A core developer asks where the fix lives in the real OpenBao code.",
    say: devAsk,
    meaning: "I'm on the core team. Where in the code was FinBank's SCRAM rotation issue fixed?",
    until: async () => (await page.getByTestId("dev-provenance").count()) > 0,
    untilMs: 25_000,
  });
  const devLine = page.getByTestId("dev-provenance").last();
  await expect.soft(devLine).toContainText(/\.go:\d+/);
  await devLine.scrollIntoViewIfNeeded().catch(() => {});
  await cue({
    step: step(6, "Source provenance"),
    title: "Only a developer sees file:line in openbao/openbao. The support engineer never did.",
    tone: "ok",
  });
  await page.waitForTimeout(2200);
  await setMic(false);

  await paceAt(105);

  // Optional scene 7: the live Jira extension, in a new window of the user's own signed-in Chrome.
  if (JIRA_URL) {
    try {
      const issueKey = process.env.DEMO_JIRA_ISSUE_KEY || "SUT-8";
      openInUserChrome(`${JIRA_URL}/browse/${issueKey}`);
      const voicePath = process.env.DEMO_JIRA_VOICE_PATH;
      await voiceOver(
        step(7, "Sutra for Jira (Atlassian Forge + Rovo)"),
        "Sutra’s guardrails inside Atlassian",
        "The same six-role RBAC, DLP redaction, and confirmation gate also run natively inside Atlassian Jira and Confluence.",
        voicePath ? 10_000 : 20_000,
        page,
      );

      if (voicePath) {
        openInUserChrome(`${JIRA_URL}${voicePath.startsWith("/") ? "" : "/"}${voicePath}`);
        await cue({ step: step(7, "Live Voice inside Jira"), title: "Sutra Voice Spike" }, page);
        await page.waitForTimeout(10_000);
      }
    } catch (err) {
      note(`Jira scene interrupted (${err instanceof Error ? err.name : "unknown error"}); continuing to the close`);
    } finally {
      await page.bringToFront().catch(() => note("Jira: could not bring Sutra back to the foreground"));
    }
  }

  // Closing scene. Agent Engine evidence only when a smoke report was given.
  if (hasEngineProof) {
    await cue({
      step: step(TOTAL_SCENES, "Vertex AI Agent Engine · 3 identity checks passed"),
      title: "Tool results · Core developer: file:line · Support engineer: release citations · Unknown user: refused (403)",
      tone: "ok",
    });
    note("Agent Engine proof shown");
    await page.waitForTimeout(3000);
  } else {
    note("Agent Engine proof omitted because no smoke report was provided");
  }
  await voiceOver(
    step(TOTAL_SCENES, "Built on"),
    JIRA_URL
      ? "Gemini Live · ADK agent on Vertex AI Agent Engine · native Atlassian Forge extension"
      : "Gemini Live · ADK agent on Vertex AI Agent Engine · mock Jira, staging and mail",
    closing,
    PHONE_PROMPTER ? 11000 : 1500,
  );
  await paceAt(120);
  note("done");
  if (REHEARSE) {
    await cue({ title: "Rehearsal complete.", presenterOnly: true });
    await page.waitForTimeout(1200);
  } else if (!TYPE_ALL) {
    toggleRecording("stopped");
    await cue(JIRA_URL
      ? { title: "Done. Stop your full-screen recording now.", presenterOnly: true }
      : { title: "Done. Recording stopped.", hint: "The video is in Videos\\Captures.", presenterOnly: true });
    await page.waitForTimeout(1500);
  }
  await hideCue();
  await stopPrompter();
  console.log("\nDemo log:\n" + log.join("\n"));
});
