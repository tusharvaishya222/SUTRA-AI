# M2 rehearsal: real Gemini Live on localhost, bounded.
#   - SUTRA_ENV=hybrid: Gemini Live is the only cloud call; text, drift and embeddings stay local.
#   - At most 3 Live sessions (3 attempts) for the whole run; each one is cut at 300 s.
#   - Uses your local ADC; no keys are read from or written to the repo, .env or the browser.
# Start it, open http://127.0.0.1:3000/voice in Chrome, and press Ctrl+C here when done.

param(
    [int]$MaxLiveSessions = 3,
    [int]$MaxSessionSec = 300
)

$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..")

if ([string]::IsNullOrWhiteSpace($env:GOOGLE_CLOUD_PROJECT)) {
    throw "Set GOOGLE_CLOUD_PROJECT before starting the rehearsal."
}

$mock = Start-Process -PassThru -NoNewWindow -FilePath "$RepoRoot\mock-services\.venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8010" `
    -WorkingDirectory "$RepoRoot\mock-services"

$env:SUTRA_ENV = "hybrid"
$env:MOCK_SERVICES_URL = "http://127.0.0.1:8010"
$env:VOICE_LIVE_ENABLED = "true"
$env:TEXT_LLM_PROVIDER = "local"
$env:GOOGLE_GENAI_USE_VERTEXAI = "true"
$env:GOOGLE_CLOUD_LOCATION = "us-central1"
$env:GEMINI_LIVE_MODEL = "gemini-3.8-live"
$env:MAX_LIVE_SESSIONS = "$MaxLiveSessions"
$env:MAX_VOICE_SESSION_SEC = "$MaxSessionSec"
$backend = Start-Process -PassThru -NoNewWindow -FilePath "$RepoRoot\backend\.venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory "$RepoRoot\backend"

$frontend = Start-Process -PassThru -NoNewWindow -FilePath "cmd.exe" `
    -ArgumentList "/c", "pnpm exec next start -H 127.0.0.1 -p 3000" -WorkingDirectory "$RepoRoot\frontend"

Write-Host "Rehearsal servers starting: Live sessions <= $MaxLiveSessions, each <= $MaxSessionSec s."
Write-Host "Open http://127.0.0.1:3000/voice in Chrome. Press Ctrl+C to stop everything."
try {
    while ($true) { Start-Sleep -Seconds 1 }
}
finally {
    foreach ($p in @($frontend, $backend, $mock)) {
        if ($p -and -not $p.HasExited) { & taskkill /PID $p.Id /T /F | Out-Null }
    }
    Write-Host "Rehearsal servers stopped."
}
