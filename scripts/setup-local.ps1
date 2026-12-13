# One-shot local setup for Sutra (Windows, Phase 1 mock mode).
# Installs uv (pip --user) if missing, Python 3.12, backend + mock-services venvs,
# frontend deps, Playwright Chromium, the openbao sparse checkout, .env and the seeded SQLite DB.

$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..")
Set-Location $RepoRoot

function Find-Uv {
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $hits = @()
    $hits += Get-ChildItem -Path (Join-Path $env:APPDATA "Python") -Filter uv.exe -Recurse -Depth 2 -ErrorAction SilentlyContinue
    $hits += Get-ChildItem -Path (Join-Path $env:USERPROFILE ".local\bin") -Filter uv.exe -ErrorAction SilentlyContinue
    $first = $hits | Select-Object -First 1
    if ($first) { return $first.FullName }
    return $null
}

Write-Host "1. Ensuring uv is installed..."
$uv = Find-Uv
if (-not $uv) {
    python -m pip install --user --quiet uv
    $uv = Find-Uv
}
if (-not $uv) { throw "uv install failed" }
$env:Path = "$(Split-Path $uv);$env:Path"
Write-Host "   uv: $uv ($(uv --version))"

Write-Host "2. Python 3.12 + backend/mock-services virtualenvs..."
uv python install 3.12
foreach ($d in @("backend", "mock-services")) {
    $venv = Join-Path $RepoRoot "$d\.venv"
    $py = Join-Path $venv "Scripts\python.exe"
    # A half-made .venv without python.exe would make "& $py" throw under -ErrorAction Stop.
    if ((Test-Path $venv) -and (-not (Test-Path $py) -or -not (& $py -c "print(1)" 2>$null))) {
        Write-Host "   Recreating broken venv in $d"
        Remove-Item -Recurse -Force $venv
    }
}
uv sync --directory backend --all-groups
uv sync --directory mock-services

Write-Host "3. Frontend dependencies + Playwright Chromium..."
if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) { npm install -g pnpm@9 }
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend exec playwright install chromium

Write-Host "4. .env, openbao sparse checkout and seed..."
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
powershell -ExecutionPolicy Bypass -File "$PSScriptRoot\sync-openbao.ps1"
uv run --directory backend python -m app.seed

Write-Host "`nSetup complete. Next:"
Write-Host "  Stack      : powershell -File scripts\dev-local.ps1"
Write-Host "  Walkthrough: powershell -File scripts\run-e2e-walkthrough.ps1"
