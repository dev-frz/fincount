#!/usr/bin/env bash
# Deploy FinCount to Cloud Run from source. Safe to re-run; each run is a new revision.
# Usage: scripts/deploy.sh   (reads .env for project, region and model)
set -euo pipefail

set -a; source .env; set +a
: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT in .env}"
APP_REGION="${CLOUD_RUN_REGION:-asia-south1}"
MODEL_LOCATION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
MODEL="${FINCOUNT_LIVE_MODEL:-gemini-3.8-live}"
SERVICE="fincount"

PROJECT_NUMBER="$(gcloud projects describe "$GOOGLE_CLOUD_PROJECT" --format='value(projectNumber)')"
RUNTIME_ACCOUNT="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

echo "Granting the runtime account Vertex AI access and Cloud Build rights (idempotent)..."
# New projects no longer give the default compute account Editor, so source
# builds fail with storage.objects.get denied until it can act as a builder.
for role in roles/aiplatform.user roles/cloudbuild.builds.builder; do
  gcloud projects add-iam-policy-binding "$GOOGLE_CLOUD_PROJECT" \
    --member="serviceAccount:${RUNTIME_ACCOUNT}" --role="$role" --quiet >/dev/null
done

echo "Deploying $SERVICE to $APP_REGION (model in $MODEL_LOCATION)..."
gcloud run deploy "$SERVICE" \
  --source . \
  --region "$APP_REGION" \
  --allow-unauthenticated \
  --session-affinity \
  --min-instances 1 \
  --max-instances 3 \
  --memory 1Gi \
  --timeout 3600 \
  --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=TRUE,FINCOUNT_OUTPUT_LANGUAGE=${FINCOUNT_OUTPUT_LANGUAGE:-ta-IN},FINCOUNT_VOICE=${FINCOUNT_VOICE:-Aoede},GOOGLE_CLOUD_PROJECT=${GOOGLE_CLOUD_PROJECT},GOOGLE_CLOUD_LOCATION=${MODEL_LOCATION},FINCOUNT_LIVE_MODEL=${MODEL}"

URL="$(gcloud run services describe "$SERVICE" --region "$APP_REGION" --format='value(status.url)')"
echo
echo "Trader page: $URL"
echo "Owner page:  $URL/owner"
echo "Health:      $URL/api/health"
