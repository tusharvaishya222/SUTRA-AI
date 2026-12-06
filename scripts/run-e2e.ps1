param(
    [switch]$SkipBuild,
    [switch]$DevServer,
    [int]$FrontendPort = 3000,
    [int]$BackendPort = 8000,
    [int]$MockPort = 8010
)

$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..")
$BackendDir = Join-Path $RepoRoot "backend"
$MockDir = Join-Path $RepoRoot "mock-services"
$FrontendDir = Join-Path $RepoRoot "frontend"

Write-Host "1. Seeding SQLite database for E2E..."
uv run --directory $BackendDir python -m app.seed
if ($LASTEXITCODE -ne 0) { throw "Seed failed" }

if (-not $SkipBuild -and -not $DevServer) {
    Write-Host "2. Building Next.js frontend..."
    $env:NEXT_PUBLIC_BACKEND_URL = "http://127.0.0.1:$BackendPort"
    $env:NEXT_PUBLIC_WS_URL = "ws://127.0.0.1:$BackendPort"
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
    $env:MOCK_SERVICES_URL = "http://127.0.0.1:$MockPort"
    $env:SESSION_REQUESTS_PER_MIN = "120"
    $env:NEXT_PUBLIC_BACKEND_URL = "http://127.0.0.1:$BackendPort"
    $env:NEXT_PUBLIC_WS_URL = "ws://127.0.0.1:$BackendPort"
    $env:E2E_BASE_URL = "http://127.0.0.1:$FrontendPort"
    $env:E2E_MOCK_URL = "http://127.0.0.1:$MockPort"

    Write-Host "3. Starting mock-services (127.0.0.1:$MockPort)..."
    $MockProc = Start-Process -FilePath "uv" -ArgumentList "run --directory `"$MockDir`" uvicorn app.main:app --host 127.0.0.1 --port $MockPort" -PassThru -WindowStyle Hidden

    Write-Host "4. Starting backend (127.0.0.1:$BackendPort)..."
    $BackendProc = Start-Process -FilePath "uv" -ArgumentList "run --directory `"$BackendDir`" uvicorn app.main:app --host 127.0.0.1 --port $BackendPort" -PassThru -WindowStyle Hidden

    Write-Host "5. Starting frontend (127.0.0.1:$FrontendPort)..."
    if ($DevServer) {
        $FrontendProc = Start-Process -FilePath "pnpm.cmd" -ArgumentList "--dir `"$FrontendDir`" exec next dev -H 127.0.0.1 -p $FrontendPort" -PassThru -WindowStyle Hidden
    } else {
        $FrontendProc = Start-Process -FilePath "pnpm.cmd" -ArgumentList "--dir `"$FrontendDir`" exec next start -H 127.0.0.1 -p $FrontendPort" -PassThru -WindowStyle Hidden
    }

    Wait-HttpReady "http://127.0.0.1:$MockPort/healthz" 30
    Wait-HttpReady "http://127.0.0.1:$BackendPort/healthz" 30
    Wait-HttpReady "http://127.0.0.1:$FrontendPort" 45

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
