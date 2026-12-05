param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("start", "stop", "demo-on", "demo-off")]
    [string]$Action,
    [string]$ProjectId = "",
    [string]$Region = "us-central1"
)

$ErrorActionPreference = "Stop"
if ($ProjectId) {
    gcloud config set project $ProjectId | Out-Null
}

switch ($Action) {
    "start" {
        Write-Host "Starting Cloud SQL instance sutra-pg..."
        gcloud sql instances patch sutra-pg --activation-policy=ALWAYS --quiet
    }
    "stop" {
        Write-Host "Stopping Cloud SQL instance sutra-pg to preserve `$100 credits..."
        gcloud sql instances patch sutra-pg --activation-policy=NEVER --quiet
    }
    "demo-on" {
        Write-Host "Enabling warm Cloud Run instance + starting Cloud SQL for live judging..."
        gcloud sql instances patch sutra-pg --activation-policy=ALWAYS --quiet
        gcloud run services update sutra-backend --region=$Region --min-instances=1 --quiet
    }
    "demo-off" {
        Write-Host "Scaling Cloud Run back to zero and stopping Cloud SQL..."
        gcloud run services update sutra-backend --region=$Region --min-instances=0 --quiet
        gcloud sql instances patch sutra-pg --activation-policy=NEVER --quiet
    }
}
