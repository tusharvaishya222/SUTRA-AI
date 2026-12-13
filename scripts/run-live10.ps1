<#
.SYNOPSIS
  Live mic test run: 10 cases on real Gemini Live (docs/09-LIVE-MIC-10-CASES.md).
.DESCRIPTION
  Needs the local stack from scripts\start-rehearsal.ps1 running. The runner drives Chrome,
  switches roles, grades each case and checks the mock services. You only read the phone
  and speak: lines appear on the phone prompter (opened over USB with adb reverse), red when
  it's your turn, with PASS/CHECK after each case.
  Before you start: wired headphones on, quiet room, phone plugged in with USB debugging on.
#>
param(
    [switch]$Type,   # dry run: the runner types every line (same Gemini Live path)
    [int]$PrompterPort = 8765,
    [string]$Url = "http://127.0.0.1:3000"
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot

foreach ($u in @("http://127.0.0.1:8010/healthz", "http://127.0.0.1:8000/api/health", $Url)) {
    try { Invoke-WebRequest $u -UseBasicParsing -TimeoutSec 5 | Out-Null }
    catch { throw "$u is not up. Start scripts\start-rehearsal.ps1 first." }
}
$health = Invoke-RestMethod "http://127.0.0.1:8000/api/health"
if ($health.env -ne "hybrid") { throw "Backend is in '$($health.env)' mode; Gemini Live needs hybrid (start-rehearsal.ps1)." }

if (-not (Get-Command adb -ErrorAction SilentlyContinue)) { throw "adb not found on PATH." }
if (-not ((adb devices) | Select-Object -Skip 1 | Where-Object { $_ -match "`tdevice$" })) {
    throw "No phone found by adb. Unlock it and allow USB debugging."
}
$prompterUrl = "http://localhost:$PrompterPort/"
adb reverse "tcp:$PrompterPort" "tcp:$PrompterPort" | Out-Null
# Open the prompter once the runner's server is up; keep the USB forward alive.
$opener = Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 8; adb shell am start -a android.intent.action.VIEW -d $u | Out-Null } -ArgumentList $prompterUrl
$watchdog = Start-Job -ScriptBlock { param($p) while ($true) { adb wait-for-device 2>$null; adb reverse "tcp:$p" "tcp:$p" 2>$null | Out-Null; Start-Sleep -Seconds 3 } } -ArgumentList $PrompterPort

Write-Host "Prompter opens on the phone ($prompterUrl). Read each red line out loud; the runner does the rest."
$env:LIVE10_URL = $Url
$env:LIVE10_TYPE = if ($Type) { "1" } else { "0" }
$env:LIVE10_PROMPTER_PORT = "$PrompterPort"
Push-Location (Join-Path $repo "frontend")
try {
    $env:NODE_PATH = (Join-Path (Get-Location).Path "node_modules")
    pnpm exec playwright test -c playwright.live10.config.ts
    exit $LASTEXITCODE
}
finally {
    foreach ($j in @($opener, $watchdog)) { if ($j) { Stop-Job $j -ErrorAction SilentlyContinue; Remove-Job $j -Force -ErrorAction SilentlyContinue } }
    Pop-Location
}
