#!/usr/bin/env bash
# Build the bundle and deploy it to Cloud Run. See deploy/CLOUD_RUN.md.
#   VERCEL_ORIGIN=https://your-site.vercel.app deploy/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

: "${VERCEL_ORIGIN:?set VERCEL_ORIGIN to the address of the Vercel site}"

python3 deploy/prepare_deploy.py

gcloud run deploy dormdeals \
  --source deploy/bundle \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 2Gi \
  --cpu 2 \
  --concurrency 8 \
  --timeout 120 \
  --max-instances 1 \
  --set-env-vars "JWT_SECRET_KEY=$(openssl rand -hex 32),ALLOWED_ORIGINS=${VERCEL_ORIGIN}"
