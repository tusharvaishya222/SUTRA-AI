<#
.SYNOPSIS
  Run the Sutra demo-video runner against the hosted app.

.DESCRIPTION
  Opens Chrome full-screen on the live app and runs the whole demo in about 2 minutes,
  without waiting for any key. At each voice step the line to say appears on your phone. Only
  your voice is used: if a line isn't heard, the phone asks you to say it again.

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

.PARAMETER JiraSiteUrl
  Base URL of the Atlassian site. Enables the optional Jira scene in a new window of your own Chrome
  and disables Game Bar auto-record.

.PARAMETER JiraIssueKey
  Jira issue to show in the optional scene (default SUT-8).

.PARAMETER JiraVoicePath
  Optional site-relative path to the Sutra Voice Spike page.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -TypeInputs -Windowed
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/record-demo.ps1 -Rehearse -Windowed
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
  [string]$JiraSiteUrl,
  [string]$JiraIssueKey = "SUT-8",
  [string]$JiraVoicePath
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$env:DEMO_JIRA_URL = if ($JiraSiteUrl) { $JiraSiteUrl.Trim().TrimEnd("/") }
$env:DEMO_JIRA_ISSUE_KEY = $null
$env:DEMO_JIRA_VOICE_PATH = $null
if ($env:DEMO_JIRA_URL) {
  $env:DEMO_JIRA_ISSUE_KEY = $JiraIssueKey
  $env:DEMO_JIRA_VOICE_PATH = $JiraVoicePath
  $ManualRecord = $true
  Write-Host "Game Bar auto-record is disabled because Jira opens in a new window of your normal Chrome. Start and stop a full-screen recording yourself to capture both Chrome and the Playwright window."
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
  } elseif ($env:DEMO_JIRA_URL) {
    Write-Host "Start your full-screen recorder when the phone countdown ends and stop it when the phone says Done."
    Write-Host "Say each line when the phone turns red. Only your voice is used; if a line isn't heard, the phone asks you to say it again."
  } else {
    Write-Host "Headphones on. Game Bar audio capture set to All (system + mic)."
    if ($ManualRecord) {
      Write-Host "Press Win+Alt+R when the phone countdown ends, and again when it says Done."
    } else {
      Write-Host "Recording starts by itself after a 5-second countdown and stops at the end."
    }
    Write-Host "Say each line when the phone turns red. Only your voice is used; if a line isn't heard, the phone asks you to say it again."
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
