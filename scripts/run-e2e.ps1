param(
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..")
$BackendDir = Join-Path $RepoRoot "backend"
$MockDir = Join-Path $RepoRoot "mock-services"
$FrontendDir = Join-Path $RepoRoot "frontend"

Write-Host "1. Seeding SQLite database for E2E..."
uv run --directory $BackendDir python -m app.seed
if ($LASTEXITCODE -ne 0) { throw "Seed failed" }

if (-not $SkipBuild) {
    Write-Host "2. Building Next.js frontend..."
    pnpm --dir $FrontendDir build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
}

$MockProc = $null
$BackendProc = $null
$FrontendProc = $null

function Wait-HttpReady([string]$Url, [int]$TimeoutSec = 30) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) {
                return
            }
        } catch {
            Start-Sleep -Milliseconds 400
        }
    }
    throw "Timed out waiting for $Url"
}

try {
    $env:MOCK_SERVICES_URL = "http://127.0.0.1:8010"

    Write-Host "3. Starting mock-services (127.0.0.1:8010)..."
    $MockProc = Start-Process -FilePath "uv" -ArgumentList "run --directory `"$MockDir`" uvicorn app.main:app --host 127.0.0.1 --port 8010" -PassThru -WindowStyle Hidden

    Write-Host "4. Starting backend (127.0.0.1:8000)..."
    $BackendProc = Start-Process -FilePath "uv" -ArgumentList "run --directory `"$BackendDir`" uvicorn app.main:app --host 127.0.0.1 --port 8000" -PassThru -WindowStyle Hidden

    Write-Host "5. Starting frontend (127.0.0.1:3000)..."
    $FrontendProc = Start-Process -FilePath "pnpm.cmd" -ArgumentList "--dir `"$FrontendDir`" exec next start -H 127.0.0.1 -p 3000" -PassThru -WindowStyle Hidden

    Wait-HttpReady "http://127.0.0.1:8010/healthz" 30
    Wait-HttpReady "http://127.0.0.1:8000/healthz" 30
    Wait-HttpReady "http://127.0.0.1:3000" 30

    Write-Host "6. Running Playwright E2E suite..."
    $env:NODE_PATH = Join-Path $FrontendDir "node_modules"
    pnpm --dir $FrontendDir test:e2e
    $TestExit = $LASTEXITCODE
    if ($TestExit -ne 0) {
        throw "Playwright E2E suite failed with exit code $TestExit"
    }
    Write-Host "All Playwright E2E tests passed!"
}
finally {
    Write-Host "Cleaning up background processes..."
    foreach ($p in @($FrontendProc, $BackendProc, $MockProc)) {
        if ($null -ne $p -and -not $p.HasExited) {
            & taskkill /PID $p.Id /T /F 2>$null | Out-Null
        }
    }
}
