<#
.SYNOPSIS
  Run the Sutra demo-video runner against the hosted app.

.DESCRIPTION
  Opens Chrome full-screen on the live app and runs the whole demo in about 2 minutes,
  without waiting for any key. At each voice step the line to say appears on your phone; if
  the mic hasn't picked it up within a few seconds, the runner types it and carries on.

  The lines to say are NOT drawn on the recorded desktop. They appear on a prompter page on
  your Android phone, opened over USB with `adb reverse` (USB debugging on). The phone only
  shows what to say and when; it has no buttons. The desktop shows short viewer captions
  (-NoCaptions hides them too).

  The runner starts and stops the Game Bar recording itself (Win+Alt+R) after a 5-second
  countdown on the phone. Use -ManualRecord to press Win+Alt+R yourself instead.

  Before you start:
    1. Put on headphones, so Sutra's voice doesn't loop back into the mic.
    2. Xbox Game Bar (Win+G) > Capture settings: turn on "Capture audio" for "All" (system + mic).
    3. Plug in the phone with USB debugging on (adb devices shows it).
  Then run this script and watch the phone. The video is saved in Videos\Captures.

.PARAMETER Url
  Base URL of the hosted app. If omitted, it is looked up with gcloud (never stored in the repo).

.PARAMETER Project
  GCP project for the URL lookup. Defaults to GOOGLE_CLOUD_PROJECT.

.PARAMETER TypeInputs
  Dry run: the runner types every line itself and never waits for keys or the mic.

.PARAMETER Rehearse
  Use the mic demo's scene timings and phone prompter with typed input and recording off.

.PARAMETER Windowed
  Use a 1366x860 window instead of full screen.

.PARAMETER NoCaptions
  Mic mode: draw nothing over the app on the desktop (no viewer captions either).

.PARAMETER ManualRecord
  Don't send Win+Alt+R; start and stop the recording yourself.

.PARAMETER PrompterPort
  Port for the phone prompter page (default 8765).

.PARAMETER AgentEngineProof
  Path to a successful agent-engine-smoke.py report for the closing proof caption.

.PARAMETER SaveJiraLogin
  Open Chrome for Atlassian sign-in and save the session instead of running the demo.
  Requires -JiraSiteUrl.

.PARAMETER JiraSiteUrl
  Base URL of the Atlassian site. Enables the optional Jira scene.

.PARAMETER JiraIssueKey
  Jira issue to show in the optional scene (default SUT-8).

.PARAMETER JiraVoicePath
  Optional site-relative path to the Sutra Voice Spike page.

.PARAMETER JiraAuthState
  Local Playwright sign-in state file (default .cache/jira-auth.json in the repo).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -TypeInputs -Windowed
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -Rehearse -Windowed
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -SaveJiraLogin -JiraSiteUrl "<YOUR_JIRA_SITE_URL>"
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -Rehearse -Windowed -Url "<SUTRA_LIVE_URL>" -JiraSiteUrl "<YOUR_JIRA_SITE_URL>"
#>
param(
  [string]$Url,
  [switch]$TypeInputs,
  [switch]$Rehearse,
  [switch]$Windowed,
  [switch]$NoCaptions,
  [switch]$ManualRecord,
  [int]$PrompterPort = 8765,
  [string]$Project = $env:GOOGLE_CLOUD_PROJECT,
  [string]$AgentEngineProof,
  [switch]$SaveJiraLogin,
  [string]$JiraSiteUrl,
  [string]$JiraIssueKey = "SUT-8",
  [string]$JiraVoicePath,
  [string]$JiraAuthState
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$env:DEMO_JIRA_URL = if ($JiraSiteUrl) { $JiraSiteUrl.Trim().TrimEnd("/") }
$env:DEMO_JIRA_ISSUE_KEY = $null
$env:DEMO_JIRA_VOICE_PATH = $null
$env:DEMO_JIRA_AUTH_STATE = $null
if ($env:DEMO_JIRA_URL) {
  if (-not $JiraAuthState) { $JiraAuthState = Join-Path $repo ".cache/jira-auth.json" }
  $JiraAuthState = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($JiraAuthState)
  $env:DEMO_JIRA_ISSUE_KEY = $JiraIssueKey
  $env:DEMO_JIRA_VOICE_PATH = $JiraVoicePath
  $env:DEMO_JIRA_AUTH_STATE = $JiraAuthState
}

if ($SaveJiraLogin) {
  if (-not $env:DEMO_JIRA_URL) { throw "Pass -JiraSiteUrl with -SaveJiraLogin." }
  $saveLogin = @'
const { chromium } = require('@playwright/test');
const { mkdir } = require('node:fs/promises');
const { dirname } = require('node:path');
const { createInterface } = require('node:readline/promises');

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: false });
  try {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.goto(process.env.DEMO_JIRA_URL, { waitUntil: 'domcontentloaded' });
    const terminal = createInterface({ input: process.stdin, output: process.stdout });
    try {
      await terminal.question('Sign in to Atlassian in Chrome. Once Jira is open, press Enter here to save your session. ');
    } finally {
      terminal.close();
    }
    const path = process.env.DEMO_JIRA_AUTH_STATE;
    await mkdir(dirname(path), { recursive: true });
    await context.storageState({ path });
    console.log('Saved Jira sign-in state to ' + path);
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error('Could not save Jira sign-in state:', error.message);
  process.exitCode = 1;
});
'@
  Push-Location (Join-Path $repo "frontend")
  try {
    node -e $saveLogin
    exit $LASTEXITCODE
  } finally {
    Pop-Location
  }
}
if ($env:DEMO_JIRA_URL -and -not (Test-Path -LiteralPath $JiraAuthState -PathType Leaf)) {
  Write-Warning "Saved Jira sign-in state is missing. Run -SaveJiraLogin with -JiraSiteUrl first. Continuing; the Jira scene may show a sign-in page."
}

if ($Rehearse) { $TypeInputs = $true }
if ($AgentEngineProof) {
  $AgentEngineProof = (Resolve-Path -LiteralPath $AgentEngineProof).Path
}

if (-not $Url) {
  if ([string]::IsNullOrWhiteSpace($Project)) {
    throw "Pass -Url or set the GCP project with -Project or GOOGLE_CLOUD_PROJECT."
  }
  $Url = gcloud run services describe sutra-live --region us-central1 --project $Project --format "value(status.url)"
  if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($Url)) {
    throw "Could not find the sutra-live URL. Pass -Url."
  }
  $Url = $Url.Trim()
}
$Url = $Url.TrimEnd("/")

try {
  $health = Invoke-RestMethod "$Url/api/health" -TimeoutSec 60
  Write-Host "App is up ($($health.status))."
} catch {
  Write-Warning "Health check failed: $($_.Exception.Message). Continuing; the first page load may wake it up."
}

$env:DEMO_URL = $Url
$env:DEMO_TYPE = if ($TypeInputs) { "1" } else { "0" }
$env:DEMO_REHEARSE = if ($Rehearse) { "1" } else { "0" }
$env:DEMO_WINDOWED = if ($Windowed) { "1" } else { "0" }
$env:DEMO_CAPTIONS = if ($NoCaptions) { "0" } else { "1" }
$env:DEMO_PROMPTER_PORT = "$PrompterPort"
$env:DEMO_AUTO_RECORD = if ($ManualRecord) { "0" } else { "1" }
$env:DEMO_AGENT_ENGINE_PROOF = $AgentEngineProof

if (-not $TypeInputs -or $Rehearse) {
  $prompterUrl = "http://localhost:$PrompterPort/"
  $adb = Get-Command adb -ErrorAction SilentlyContinue
  if (-not $adb) {
    Write-Warning "adb not found on PATH. Install Android platform-tools, or open $prompterUrl on the phone some other way."
  } else {
    $devices = (adb devices) | Select-Object -Skip 1 | Where-Object { $_ -match "	device$" }
    if (-not $devices) {
      Write-Warning "No phone found by adb (check the cable and that USB debugging is allowed)."
    } else {
      adb reverse "tcp:$PrompterPort" "tcp:$PrompterPort" | Out-Null
      Write-Host "Phone: forwarded $prompterUrl over USB."
      # Open after the runner's server is up (it starts with the browser).
      Start-Job -ScriptBlock {
        param($u)
        Start-Sleep -Seconds 8
        adb shell am start -a android.intent.action.VIEW -d $u | Out-Null
      } -ArgumentList $prompterUrl | Out-Null
      # A loose cable drops the forward; keep re-applying it. The phone page reconnects itself.
      $watchdog = Start-Job -ScriptBlock {
        param($p)
        while ($true) {
          adb wait-for-device 2>$null
          adb reverse "tcp:$p" "tcp:$p" 2>$null | Out-Null
          Start-Sleep -Seconds 3
        }
      } -ArgumentList $PrompterPort
    }
  }
  Write-Host ""
  Write-Host "The prompter opens on your phone ($prompterUrl). Just watch it."
  if ($Rehearse) {
    Write-Host "Rehearsal: say each line when the phone turns red. The runner will type it after the speaking cue."
  } else {
    Write-Host "Headphones on. Game Bar audio capture set to All (system + mic)."
    if ($ManualRecord) {
      Write-Host "Press Win+Alt+R when the phone countdown ends, and again when it says Done."
    } else {
      Write-Host "Recording starts by itself after a 5-second countdown and stops at the end."
    }
    Write-Host "Say each line when the phone turns red. If the mic misses it, the runner types it."
  }
  Write-Host ""
}

Push-Location (Join-Path $repo "frontend")
try {
  $env:NODE_PATH = (Join-Path (Get-Location).Path "node_modules")
  pnpm exec playwright test -c playwright.demo.config.ts
  exit $LASTEXITCODE
} finally {
  if ($watchdog) { Stop-Job $watchdog -ErrorAction SilentlyContinue; Remove-Job $watchdog -Force -ErrorAction SilentlyContinue }
  Pop-Location
}
