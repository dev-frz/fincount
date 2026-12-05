#!/usr/bin/env bash
# One-time Google Cloud setup for FinCount. Safe to re-run.
# Usage: scripts/setup_gcp.sh <project-id> [app-region] [model-location]
#   app-region:     where Cloud Run and Firestore live, default asia-south1 (Mumbai)
#   model-location: where Vertex AI serves the Live model, default us-central1
#                   (the native-audio Live model is not served from India)
set -euo pipefail

PROJECT_ID="${1:?usage: scripts/setup_gcp.sh <project-id> [app-region] [model-location]}"
APP_REGION="${2:-asia-south1}"
MODEL_LOCATION="${3:-us-central1}"

echo "Project: $PROJECT_ID   App region: $APP_REGION   Model location: $MODEL_LOCATION"
gcloud config set project "$PROJECT_ID"

echo "Enabling APIs (takes a minute the first time)..."
gcloud services enable \
  aiplatform.googleapis.com \
  run.googleapis.com \
  firestore.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com

echo "Application default credentials for local development..."
gcloud auth application-default login
gcloud auth application-default set-quota-project "$PROJECT_ID"

if ! gcloud firestore databases describe --database='(default)' >/dev/null 2>&1; then
  echo "Creating the Firestore database in $APP_REGION..."
  gcloud firestore databases create --location="$APP_REGION" --database='(default)'
else
  echo "Firestore database already exists in: $(gcloud firestore databases describe --database='(default)' --format='value(locationId)')"
fi

cat > .env <<ENV
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=$PROJECT_ID
GOOGLE_CLOUD_LOCATION=$MODEL_LOCATION
CLOUD_RUN_REGION=$APP_REGION
FINCOUNT_LIVE_MODEL=gemini-live-2.5-flash-native-audio
ENV
echo "Wrote .env. Now run:  set -a; source .env; set +a; python scripts/check_gcp.py"
