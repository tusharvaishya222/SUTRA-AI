param(
    [switch]$SkipBuild,
    [switch]$Headless,
    [int]$SlowMoMs = 600,
    [int]$DwellMs = 2200
)

# Slow, headed, narrated Playwright walkthrough of the Sutra prototype.
# Each case/step is written in a caption panel on the page; a video is saved per test.

$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..")
$BackendDir = Join-Path $RepoRoot "backend"
$MockDir = Join-Path $RepoRoot "mock-services"
$FrontendDir = Join-Path $RepoRoot "frontend"

# Make a pip --user install of uv discoverable for this process only.
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $candidates = @()
    $candidates += Get-ChildItem -Path (Join-Path $env:APPDATA "Python") -Filter uv.exe -Recurse -Depth 2 -ErrorAction SilentlyContinue
    $candidates += Get-ChildItem -Path (Join-Path $env:USERPROFILE ".local\bin") -Filter uv.exe -ErrorAction SilentlyContinue
    $uvExe = $candidates | Select-Object -First 1
    if ($uvExe) {
        $env:Path = "$($uvExe.DirectoryName);$env:Path"
        Write-Host "Using uv at $($uvExe.FullName)"
    } else {
        throw "uv not found. Install it with: python -m pip install --user uv"
    }
}

Write-Host "1. Re-seeding SQLite database..."
uv run --directory $BackendDir python -m app.seed
if ($LASTEXITCODE -ne 0) { throw "Seed failed" }

if (-not $SkipBuild) {
    Write-Host "2. Building Next.js frontend..."
    pnpm --dir $FrontendDir build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
}

function Wait-HttpReady([string]$Url, [int]$TimeoutSec = 45) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) { return }
        } catch { Start-Sleep -Milliseconds 400 }
    }
    throw "Timed out waiting for $Url"
}

$procs = @()
try {
    $env:MOCK_SERVICES_URL = "http://127.0.0.1:8010"
    Write-Host "3. Starting mock-services, backend and frontend..."
    $procs += Start-Process -FilePath "uv" -ArgumentList "run --directory `"$MockDir`" uvicorn app.main:app --host 127.0.0.1 --port 8010" -PassThru -WindowStyle Hidden
    $procs += Start-Process -FilePath "uv" -ArgumentList "run --directory `"$BackendDir`" uvicorn app.main:app --host 127.0.0.1 --port 8000" -PassThru -WindowStyle Hidden
    $procs += Start-Process -FilePath "pnpm.cmd" -ArgumentList "--dir `"$FrontendDir`" exec next start -H 127.0.0.1 -p 3000" -PassThru -WindowStyle Hidden

    Wait-HttpReady "http://127.0.0.1:8010/healthz"
    Wait-HttpReady "http://127.0.0.1:8000/healthz"
    Wait-HttpReady "http://127.0.0.1:3000"

    Write-Host "4. Running narrated walkthrough (slowMo=${SlowMoMs}ms, dwell=${DwellMs}ms)..."
    $env:NODE_PATH = Join-Path $FrontendDir "node_modules"
    $env:SUTRA_WALK_SLOWMO_MS = "$SlowMoMs"
    $env:SUTRA_WALK_DWELL_MS = "$DwellMs"
    $env:SUTRA_WALK_HEADLESS = if ($Headless) { "1" } else { "0" }
    pnpm --dir $FrontendDir exec playwright test -c playwright.walkthrough.config.ts
    $TestExit = $LASTEXITCODE

    Write-Host "`nResults : $FrontendDir\test-results\walkthrough-results.json"
    Write-Host "Report  : pnpm --dir frontend exec playwright show-report playwright-report-walkthrough"
    if ($TestExit -ne 0) { throw "Walkthrough had failing CORE cases (exit $TestExit)" }
}
finally {
    Write-Host "Stopping background services..."
    foreach ($p in $procs) {
        if ($null -ne $p -and -not $p.HasExited) { & taskkill /PID $p.Id /T /F 2>$null | Out-Null }
    }
}
