#!/usr/bin/env bash
# One-time Google Cloud setup for FinCount. Safe to re-run.
# Usage: scripts/setup_gcp.sh <project-id> [region]
set -euo pipefail

PROJECT_ID="${1:?usage: scripts/setup_gcp.sh <project-id> [region]}"
REGION="${2:-us-central1}"

echo "Project: $PROJECT_ID   Region: $REGION"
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
  echo "Creating the Firestore database..."
  gcloud firestore databases create --location="$REGION" --database='(default)'
fi

cat > .env <<EOF
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=$PROJECT_ID
GOOGLE_CLOUD_LOCATION=$REGION
FINCOUNT_LIVE_MODEL=gemini-live-2.5-flash-native-audio
EOF
echo "Wrote .env. Now run:  set -a; source .env; set +a; python scripts/check_gcp.py"
