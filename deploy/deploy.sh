#!/usr/bin/env bash
# Build the image, push it to GHCR and run it on Azure Container Apps.
# See deploy/AZURE.md.
#   VERCEL_ORIGIN=https://your-site.vercel.app deploy/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

: "${VERCEL_ORIGIN:?set VERCEL_ORIGIN to the address of the Vercel site}"
LOCATION="${LOCATION:-northcentralus}"
GROUP=dormdeals
APP=dormdeals
ENVIRONMENT=dormdeals-env
# a new tag each time, so Azure always sees a new image
IMAGE="ghcr.io/ktran113/dormdeals:$(git rev-parse --short HEAD)-$(date +%Y%m%d%H%M)"

python3 deploy/prepare_deploy.py

# Azure runs amd64; without --platform an Apple Silicon Mac builds arm64
docker build --platform linux/amd64 -t "$IMAGE" deploy/bundle
docker push "$IMAGE"

if az containerapp show -n "$APP" -g "$GROUP" >/dev/null 2>&1; then
  az containerapp update -n "$APP" -g "$GROUP" --image "$IMAGE" \
    --set-env-vars "ALLOWED_ORIGINS=${VERCEL_ORIGIN}" --output none
else
  read -r -p "Make the GHCR package 'dormdeals' public (see deploy/AZURE.md), then press Enter. "

  az group create -n "$GROUP" -l "$LOCATION" --output none
  az containerapp env show -n "$ENVIRONMENT" -g "$GROUP" >/dev/null 2>&1 ||
    az containerapp env create -n "$ENVIRONMENT" -g "$GROUP" -l "$LOCATION" \
      --logs-destination none --output none
  az containerapp create -n "$APP" -g "$GROUP" --environment "$ENVIRONMENT" \
    --image "$IMAGE" --ingress external --target-port 8080 \
    --cpu 1.0 --memory 2.0Gi --min-replicas 0 --max-replicas 1 \
    --secrets "jwt=$(openssl rand -hex 32)" \
    --env-vars "JWT_SECRET_KEY=secretref:jwt" "ALLOWED_ORIGINS=${VERCEL_ORIGIN}" \
    --output none
fi

echo "https://$(az containerapp show -n "$APP" -g "$GROUP" \
  --query properties.configuration.ingress.fqdn -o tsv)"
