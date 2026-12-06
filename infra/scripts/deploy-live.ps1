# M3: deploy the single-origin Gemini Live demo to Cloud Run (one service, one container).
#
#   powershell -ExecutionPolicy Bypass -File infra\scripts\deploy-live.ps1            # deploy
#   powershell -ExecutionPolicy Bypass -File infra\scripts\deploy-live.ps1 -DryRun    # print the plan only
#
# What it creates in the project (and nothing else):
#   - APIs: run, cloudbuild, artifactregistry, aiplatform
#   - Artifact Registry docker repo "sutra" in the region
#   - Service account sutra-live-runtime with roles/aiplatform.user only (no key is created)
#   - Service account sutra-live-build for Cloud Build, with only: read on the Cloud Build source
#     bucket, artifactregistry.writer on the "sutra" repo, logging.logWriter (newer projects build
#     as the default compute account, which cannot even read its own uploaded source)
#   - Cloud Run service "sutra-live": min 0 / max 1 instances, concurrency 10, 900 s request
#     timeout, 1 vCPU / 1 GiB, open public URL (no access code). Cost is bounded by the Live
#     session caps, the per-session time and idle limits, and the per-IP session rate limit.
#     Keep the URL out of the repo: share it only in the hackathon submission.
#
# Secrets: the token-signing secret is generated here on every deploy and stored nowhere.
# The URL is not printed; read it with gcloud run services describe. No Google credentials
# are created or downloaded: Cloud Run uses the runtime service account through the metadata
# server, and your gcloud login (ADC) runs this script.

param(
    [string]$Project = $env:GOOGLE_CLOUD_PROJECT,
    [string]$Region = "us-central1",
    [string]$Service = "sutra-live",
    [string]$Repo = "sutra",
    [string]$LiveModel = "gemini-3.8-live",
    [int]$MaxLiveSessions = 20,
    [int]$MaxSessionSec = 300,
    [int]$LiveIdleSec = 120,
    # Agent Engine -> POST /api/agent-tools/*: Secret Manager secret holding the shared key
    # (empty = endpoint stays disabled), and the server-side role directory for its callers.
    [string]$AgentKeySecret = "sutra-agent-service-key",
    [string]$AgentRoleMap = "core-dev@sutra.demo=core_dev,support@sutra.demo=support_engineer,partner@sutra.demo=partner_tech",
    [switch]$DryRun
)

if (-not $Project) {
    throw "Missing GCP project id. Pass -Project <gcp-project-id> or set GOOGLE_CLOUD_PROJECT."
}

$ErrorActionPreference = "Continue"   # gcloud writes progress to stderr; check exit codes instead
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..\..")
$Sa = "sutra-live-runtime@$Project.iam.gserviceaccount.com"
$BuildSa = "sutra-live-build@$Project.iam.gserviceaccount.com"
$SourceBucket = "gs://${Project}_cloudbuild"
$Tag = Get-Date -Format "yyyyMMdd-HHmmss"
$Image = "$Region-docker.pkg.dev/$Project/$Repo/${Service}:$Tag"

function Invoke-Step([string]$Title, [string[]]$GcloudArgs, [switch]$AllowFail) {
    Write-Host "`n== $Title" -ForegroundColor Cyan
    Write-Host ("   gcloud " + ($GcloudArgs -join " "))
    if ($DryRun) { return $true }
    & gcloud @GcloudArgs
    if ($LASTEXITCODE -ne 0) {
        if ($AllowFail) { return $false }
        throw "Step failed (exit $LASTEXITCODE): $Title"
    }
    return $true
}

function Test-Gcloud([string[]]$GcloudArgs) {
    if ($DryRun) { return $true }
    & gcloud @GcloudArgs *> $null
    return ($LASTEXITCODE -eq 0)
}

function New-Secret([int]$Bytes) {
    $buf = New-Object byte[] $Bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buf)
    return ([Convert]::ToBase64String($buf) -replace '[+/=]', '')
}

if (-not (Test-Path (Join-Path $RepoRoot ".cache\openbao-repo\CODEOWNERS"))) {
    throw "Missing .cache\openbao-repo (read-only openbao checkout used to seed the catalog)."
}

Invoke-Step "Enable APIs" @("services", "enable", "run.googleapis.com", "cloudbuild.googleapis.com",
    "artifactregistry.googleapis.com", "aiplatform.googleapis.com", "--project", $Project) | Out-Null

if (-not (Test-Gcloud @("artifacts", "repositories", "describe", $Repo, "--location", $Region, "--project", $Project))) {
    Invoke-Step "Create Artifact Registry repo $Repo" @("artifacts", "repositories", "create", $Repo,
        "--repository-format", "docker", "--location", $Region, "--project", $Project) | Out-Null
}

if (-not (Test-Gcloud @("iam", "service-accounts", "describe", $Sa, "--project", $Project))) {
    Invoke-Step "Create runtime service account" @("iam", "service-accounts", "create", "sutra-live-runtime",
        "--display-name", "Sutra Live Cloud Run runtime", "--project", $Project) | Out-Null
}
Invoke-Step "Grant roles/aiplatform.user (only role)" @("projects", "add-iam-policy-binding", $Project,
    "--member", "serviceAccount:$Sa", "--role", "roles/aiplatform.user", "--condition", "None",
    "--quiet") | Out-Null

$NewBuildSa = $false
if (-not (Test-Gcloud @("iam", "service-accounts", "describe", $BuildSa, "--project", $Project))) {
    Invoke-Step "Create build service account" @("iam", "service-accounts", "create", "sutra-live-build",
        "--display-name", "Sutra Live Cloud Build", "--project", $Project) | Out-Null
    $NewBuildSa = $true
}
if (-not (Test-Gcloud @("storage", "buckets", "describe", $SourceBucket, "--project", $Project))) {
    Invoke-Step "Create Cloud Build source bucket" @("storage", "buckets", "create", $SourceBucket,
        "--location", $Region, "--uniform-bucket-level-access", "--project", $Project) | Out-Null
}
Invoke-Step "Build SA: read the uploaded source" @("storage", "buckets", "add-iam-policy-binding", $SourceBucket,
    "--member", "serviceAccount:$BuildSa", "--role", "roles/storage.objectViewer", "--project", $Project) | Out-Null
Invoke-Step "Build SA: push to the sutra repo only" @("artifacts", "repositories", "add-iam-policy-binding", $Repo,
    "--location", $Region, "--member", "serviceAccount:$BuildSa", "--role", "roles/artifactregistry.writer",
    "--project", $Project) | Out-Null
Invoke-Step "Build SA: write build logs" @("projects", "add-iam-policy-binding", $Project,
    "--member", "serviceAccount:$BuildSa", "--role", "roles/logging.logWriter", "--condition", "None",
    "--quiet") | Out-Null
if ($NewBuildSa -and -not $DryRun) {
    Write-Host "   waiting 60 s for the new IAM bindings to propagate..."
    Start-Sleep -Seconds 60
}

Invoke-Step "Build image with Cloud Build ($Image)" @("builds", "submit", $RepoRoot,
    "--config", (Join-Path $RepoRoot "infra\cloudbuild.live.yaml"),
    "--service-account", "projects/$Project/serviceAccounts/$BuildSa",
    "--substitutions", "_IMAGE=$Image", "--project", $Project) | Out-Null

$JwtSecret = New-Secret 48

# "^##^" switches gcloud's list delimiter so values could contain commas.
$EnvVars = "^##^" + (@(
    "SUTRA_ENV=hybrid",
    "SUTRA_HOSTED=true",
    "GOOGLE_GENAI_USE_VERTEXAI=true",
    "GOOGLE_CLOUD_PROJECT=$Project",
    "GOOGLE_CLOUD_LOCATION=$Region",
    "GEMINI_LIVE_MODEL=$LiveModel",
    "MAX_LIVE_SESSIONS=$MaxLiveSessions",
    "MAX_LIVE_SESSIONS_PER_USER=5",
    "MAX_VOICE_SESSION_SEC=$MaxSessionSec",
    "LIVE_IDLE_SEC=$LiveIdleSec",
    "SUTRA_JWT_SECRET=$JwtSecret",
    "GEMINI_ENTERPRISE_ROLE_MAP=$AgentRoleMap"
) -join "##")

$DeployArgs = @("run", "deploy", $Service, "--image", $Image, "--region", $Region, "--project", $Project,
    "--service-account", $Sa, "--allow-unauthenticated",
    "--min-instances", "0", "--max-instances", "1", "--concurrency", "10",
    "--timeout", "900", "--cpu", "1", "--memory", "1Gi", "--port", "8080",
    "--set-env-vars", $EnvVars)
if ($AgentKeySecret) {
    # The runtime SA needs roles/secretmanager.secretAccessor on this secret only.
    $DeployArgs += @("--set-secrets", "AGENT_SERVICE_KEY=${AgentKeySecret}:latest")
}
Write-Host "`n== Deploy Cloud Run service $Service" -ForegroundColor Cyan
Write-Host "   gcloud run deploy $Service --image $Image --service-account $Sa --min-instances 0 --max-instances 1 --concurrency 10 --timeout 900 --cpu 1 --memory 1Gi --allow-unauthenticated --set-env-vars <hidden: includes the signing secret>"
if (-not $DryRun) {
    & gcloud @DeployArgs
    if ($LASTEXITCODE -ne 0) { throw "Cloud Run deploy failed (exit $LASTEXITCODE)" }
    Write-Host "`nDeployed $Service. Get the URL (keep it out of the repo):" -ForegroundColor Green
    Write-Host "   gcloud run services describe $Service --region $Region --project $Project --format `"value(status.url)`""
    Write-Host "Check it:  curl <URL>/api/health   (Cloud Run reserves /healthz)"
} else {
    Write-Host "`nDry run only: nothing was created or deployed."
}
