# Deploying to Google Cloud Run

Cloud Run builds the image remotely, so Docker is not needed locally — only the
`gcloud` CLI, or the browser-based Cloud Shell, which needs nothing installed.

## One-time setup

1. Install the CLI: `brew update && brew install --cask gcloud-cli`
2. In the [Cloud console](https://console.cloud.google.com), create a project and
   link a billing account to it.
3. Under Billing, then Budgets & alerts, add a small budget (for example $5).
   An alert emails you. It does not stop spending.
4. Log in and enable the services:

```bash
gcloud auth login
gcloud config set project <YOUR_PROJECT_ID>
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
```

## Deploy

From the repo root, with the address of the Vercel site:

```bash
VERCEL_ORIGIN=https://<your-site>.vercel.app deploy/deploy.sh
```

The script needs `backend/data/` to hold the SigLIP index, its id map and
`dorm_deals.slim.db` (`python deploy/slim_db.py` makes the last one). It prints a
`https://dormdeals-*.run.app` URL. Put that URL in `BACKEND_URL` in
`frontend/js/config.js`, and in a GitHub repository variable named `BACKEND_URL`
for the daily health check.

Each deploy sets a new `JWT_SECRET_KEY`, which logs everyone out.

## Why those flags

| flag | reason |
|---|---|
| `--memory 2Gi` | room for torch and the SigLIP weights |
| `--cpu 2` | inference is CPU-bound, and `main.py` pins one thread per request |
| `--concurrency 8` | the default of 80 would queue 80 CPU-bound inferences onto 2 cores |
| `--timeout 120` | leaves time for a cold start |
| `--max-instances 1` | enough for a demo, and caps spend |

## Cost

Prices read from the [Cloud Run pricing page](https://cloud.google.com/run/pricing)
on 2026-12-22, for us-central1 with request-based billing. Check them again
before relying on them.

- Free each month: 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million
  requests. At 2 vCPU and 2 GiB that is about 25 hours of active instance time.
- After that: about $0.19 per active instance hour.
- One instance busy all month would be about $135.
- Image storage is billed by Artifact Registry above 0.5 GiB. Delete old images
  to keep it small.

Scale-to-zero means the first request after an idle period is slow. Measure it
with `python backend/src/scripts/measure_cold_start.py <URL>`; results go in
`results/cold_start.md`.

## Checks after deploying

```bash
URL=$(gcloud run services describe dormdeals --region us-central1 --format='value(status.url)')
curl -s $URL/health                  # {"status":"ok","indexed":14873}
curl -s -o /dev/null -w '%{http_code}\n' $URL/   # 200, serves the frontend
```

If `/health` reports `indexed: 0`, the data files were excluded from the build —
check that `deploy/bundle/.gcloudignore` exists, since gcloud otherwise falls
back to `.gitignore`, which excludes `backend/data/`.
