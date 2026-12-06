# SUPERSEDED for the hackathon submission by infra/scripts/deploy-live.ps1 (single service,
# no Cloud SQL). Kept for reference only; do not run.
param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$Region = "us-central1",
    [string]$LiveModel = "gemini-live-2.5-flash-preview",
    [string]$CodeModel = "gemini-2.5-pro",
    [string]$FastModel = "gemini-2.5-flash"
)

$ErrorActionPreference = "Stop"
$RepoRoot = [System.IO.Path]::GetFullPath("$PSScriptRoot\..\..")
$SaEmail = "sutra-runtime-sa@$ProjectId.iam.gserviceaccount.com"
$ImageBase = "${Region}-docker.pkg.dev/${ProjectId}/sutra-repo"

Write-Host "1. Building mock-services & backend images remotely via Cloud Build..."
gcloud builds submit $RepoRoot --config="$RepoRoot\infra\cloudbuild.yaml" --substitutions="_REGION=$Region"

Write-Host "2. Deploying sutra-mock-services to Cloud Run..."
gcloud run deploy sutra-mock-services `
    --image="${ImageBase}/sutra-mock-services:latest" `
    --region=$Region `
    --min-instances=0 --max-instances=2 `
    --allow-unauthenticated
$MockUrl = gcloud run services describe sutra-mock-services --region=$Region --format="value(status.url)"

Write-Host "3. Deploying sutra-backend (WebSocket session affinity + 3600s timeout)..."
gcloud run deploy sutra-backend `
    --image="${ImageBase}/sutra-backend:latest" `
    --region=$Region `
    --service-account=$SaEmail `
    --add-cloudsql-instances="${ProjectId}:${Region}:sutra-pg" `
    --timeout=3600 `
    --session-affinity `
    --min-instances=0 --max-instances=3 `
    --set-env-vars="SUTRA_ENV=gcp,GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=$ProjectId,GOOGLE_CLOUD_LOCATION=$Region,MOCK_SERVICES_URL=$MockUrl,ARTIFACT_DIR=gs://sutra-artifacts-$ProjectId,GEMINI_LIVE_MODEL=$LiveModel,GEMINI_CODE_MODEL=$CodeModel,GEMINI_FAST_MODEL=$FastModel" `
    --allow-unauthenticated
$BackendUrl = gcloud run services describe sutra-backend --region=$Region --format="value(status.url)"
$WsUrl = $BackendUrl -replace "^https://", "wss://"

Write-Host "4. Rebuilding & deploying sutra-frontend pointing to $BackendUrl..."
gcloud builds submit $RepoRoot --config="$RepoRoot\infra\cloudbuild.yaml" `
    --substitutions="_REGION=$Region,_BACKEND_URL=$BackendUrl,_WS_URL=$WsUrl"
gcloud run deploy sutra-frontend `
    --image="${ImageBase}/sutra-frontend:latest" `
    --region=$Region `
    --min-instances=0 --max-instances=2 `
    --allow-unauthenticated
$FrontendUrl = gcloud run services describe sutra-frontend --region=$Region --format="value(status.url)"

Write-Host "`nDeployed Sutra URLs:"
Write-Host "  Mock Services : $MockUrl"
Write-Host "  Backend / WS  : $BackendUrl ($WsUrl)"
Write-Host "  Frontend PWA  : $FrontendUrl"
