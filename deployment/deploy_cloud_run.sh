#!/usr/bin/env bash
# Cloud Run source-based deployment (builds remotely via Cloud Build; no local Docker required).
set -euo pipefail

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT before deploying}"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
SERVICE_NAME="${CLOUD_RUN_SERVICE:-smart-travel-budget-concierge}"

echo "Deploying ${SERVICE_NAME} to Cloud Run in project=${PROJECT_ID}, region=${REGION}..."

gcloud run deploy "${SERVICE_NAME}" \
  --source . \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --allow-unauthenticated \
  --memory 1Gi \
  --cpu 1 \
  --min-instances 0 \
  --max-instances 3 \
  --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},OTEL_EXPORTER=console,LOG_FORMAT=json"

echo "Deployment complete. Verify /healthz and /.well-known/agent.json on the service URL."
