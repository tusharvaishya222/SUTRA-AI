param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$Region = "us-central1",
    [Parameter(Mandatory = $true)][string]$DbPassword
)

$ErrorActionPreference = "Stop"
gcloud config set project $ProjectId

Write-Host "1. Enabling required Google Cloud APIs..."
gcloud services enable `
    aiplatform.googleapis.com `
    run.googleapis.com `
    sqladmin.googleapis.com `
    storage.googleapis.com `
    secretmanager.googleapis.com `
    bigquery.googleapis.com `
    discoveryengine.googleapis.com `
    cloudbuild.googleapis.com `
    artifactregistry.googleapis.com `
    logging.googleapis.com `
    monitoring.googleapis.com

Write-Host "2. Creating least-privilege runtime service account..."
$SaName = "sutra-runtime-sa"
$SaEmail = "$SaName@$ProjectId.iam.gserviceaccount.com"
gcloud iam service-accounts create $SaName --display-name="Sutra Runtime SA"

foreach ($Role in @(
    "roles/aiplatform.user",
    "roles/cloudsql.client",
    "roles/storage.objectAdmin",
    "roles/secretmanager.secretAccessor",
    "roles/bigquery.dataEditor",
    "roles/logging.logWriter"
)) {
    gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$SaEmail" --role="$Role"
}

Write-Host "3. Provisioning Artifact Registry, GCS bucket, BigQuery dataset & Cloud SQL..."
gcloud artifacts repositories create sutra-repo --repository-format=docker --location=$Region
gcloud storage buckets create "gs://sutra-artifacts-$ProjectId" --location=$Region --uniform-bucket-level-access
bq mk --dataset --location=US "${ProjectId}:sutra_telemetry"

gcloud sql instances create sutra-pg `
    --database-version=POSTGRES_16 `
    --tier=db-f1-micro `
    --region=$Region `
    --storage-size=10GB `
    --storage-auto-increase

gcloud sql databases create sutra --instance=sutra-pg
gcloud sql users set-password postgres --instance=sutra-pg --password="$DbPassword"

Write-Host "4. Creating Secret Manager placeholders..."
"replace-with-strong-jwt-secret" | gcloud secrets create SUTRA_JWT_SECRET --data-file=-
"replace-with-github-webhook-secret" | gcloud secrets create GITHUB_WEBHOOK_SECRET --data-file=-

Write-Host "Bootstrap complete! Remember to run 'CREATE EXTENSION IF NOT EXISTS vector;' on sutra-pg and set a `$100 billing alert."
