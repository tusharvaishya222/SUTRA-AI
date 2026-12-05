$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..")
$BackendDir = Join-Path $RepoRoot "backend"
$MockDir = Join-Path $RepoRoot "mock-services"
$FrontendDir = Join-Path $RepoRoot "frontend"

Write-Host "1. Syncing openbao/openbao (if needed) & seeding local SQLite database..."
powershell -ExecutionPolicy Bypass -File "$PSScriptRoot\sync-openbao.ps1"
uv run --directory $BackendDir python -m app.seed

$env:MOCK_SERVICES_URL = "http://127.0.0.1:8010"
$MockProc = $null
$BackendProc = $null
$FrontendProc = $null

try {
    Write-Host "2. Launching mock-services on http://127.0.0.1:8010..."
    $MockProc = Start-Process -FilePath "uv" -ArgumentList "run --directory `"$MockDir`" uvicorn app.main:app --host 127.0.0.1 --port 8010" -PassThru

    Write-Host "3. Launching backend & WS gateway on http://127.0.0.1:8000..."
    $BackendProc = Start-Process -FilePath "uv" -ArgumentList "run --directory `"$BackendDir`" uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload" -PassThru

    Write-Host "4. Launching Next.js PWA on http://127.0.0.1:3000..."
    $FrontendProc = Start-Process -FilePath "pnpm.cmd" -ArgumentList "--dir `"$FrontendDir`" dev" -PassThru

    Write-Host "`nSutra local stack is running!"
    Write-Host "  Voice UI : http://127.0.0.1:3000/voice"
    Write-Host "  Console  : http://127.0.0.1:3000/console"
    Write-Host "Press Ctrl+C to stop all services."
    Wait-Process -Id $FrontendProc.Id
}
finally {
    foreach ($p in @($FrontendProc, $BackendProc, $MockProc)) {
        if ($null -ne $p -and -not $p.HasExited) {
            & taskkill /PID $p.Id /T /F 2>$null | Out-Null
        }
    }
}
