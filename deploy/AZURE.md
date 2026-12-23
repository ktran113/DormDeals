# Deploying to Azure Container Apps

For an Azure for Students subscription. The image is built on your machine and
stored in GitHub's container registry (GHCR), because Azure has paused cloud
image builds (ACR Tasks) on free credit, and its registry costs about $5 a month.

## One-time setup

1. Sign up at [Azure for Students](https://azure.microsoft.com/en-us/free/students)
   with your school email. No card is needed.
2. Install the tools and start a local Docker engine:

```bash
brew update
brew install azure-cli colima docker docker-buildx
mkdir -p ~/.docker/cli-plugins
ln -sfn "$(brew --prefix)/opt/docker-buildx/bin/docker-buildx" ~/.docker/cli-plugins/docker-buildx
colima start --vm-type vz --vz-rosetta=false --cpu 4 --memory 4 --disk 40
```

Rosetta is off on purpose: on macOS 13 the build fails with `rosetta error:
unhandled auxillary vector type 28`. Without it the amd64 build runs under QEMU,
which is slower.

If `az` says `Python 3.14 not found`, install it in its own environment instead,
using any Python 3.14, and activate it in each new terminal:

```bash
python3.14 -m venv ~/.azure-cli-venv
source ~/.azure-cli-venv/bin/activate
pip install azure-cli
```

3. Log in to Azure and enable Container Apps:

```bash
az login
az account set --subscription "Azure for Students"
az account show --query name -o tsv
az extension add --name containerapp --upgrade
az provider register --namespace Microsoft.App --wait
```

   If your school account has other subscriptions, one of them may be the
   default. `deploy.sh` uses whichever is active, so check the name before
   deploying.

4. On GitHub, create a classic personal access token with only the
   `write:packages` scope, then paste it at the password prompt:

```bash
docker login ghcr.io -u ktran113
```

## Deploy

From the repo root, with the address of the Vercel site:

```bash
VERCEL_ORIGIN=https://<your-site>.vercel.app deploy/deploy.sh
```

The script needs `backend/data/` to hold the SigLIP index, its id map and
`dorm_deals.slim.db` (`python deploy/slim_db.py` makes the last one).

On the first run it pauses after pushing the image so you can make the package
public: your GitHub profile, Packages, `dormdeals`, Package settings, Change
visibility. **A public image can be downloaded by anyone.** It holds the code,
the model, the product catalog and the index, but no accounts and no secrets.

The script prints the backend URL. Put it in `BACKEND_URL` in
`frontend/js/config.js`, and in a GitHub repository variable named `BACKEND_URL`
for the daily health check.

Student subscriptions only allow some regions. The default is
`northcentralus`. If it is refused, list the allowed ones and add
`LOCATION=<region>` to the command:

```bash
az policy assignment list --query "[].parameters.listOfAllowedLocations.value" -o tsv
```

## Moving to a managed Postgres

Until `DATABASE_URL` is set, the API serves FAISS and SQLite from the image and
accounts are lost on restart. These steps have been run against a local
Postgres only, not against a managed one or on Azure.

1. Choose a provider ([DATABASE.md](DATABASE.md)) and create the database with
   Postgres 17. Check the provider's current free limits first. Migrations and the import need a direct
   or session-mode connection, not a transaction pooler.
2. From `backend/src/`, create the schema and copy the catalog (not the
   accounts). `read -s` keeps the password out of your shell history:

```bash
read -rs DATABASE_URL && export DATABASE_URL   # paste postgresql://..., press Enter
alembic upgrade head
python scripts/import_sqlite.py
```

3. Deploy the new image with `deploy/deploy.sh` as below, then give the app the
   URL as a secret, **and replace `JWT_SECRET_KEY` in the same step**. The new
   database numbers users from 1 again, so a login token issued by the old
   SQLite deployment would sign its holder in as whoever gets that number next.
   Changing the key logs everyone out:

```bash
az containerapp secret set -n dormdeals -g dormdeals \
  --secrets "db=$DATABASE_URL" "jwt=$(openssl rand -hex 32)"
az containerapp update -n dormdeals -g dormdeals \
  --set-env-vars "DATABASE_URL=secretref:db"
unset DATABASE_URL
```

4. Check `/health` reports 14873, register an account, deploy again and log in
   with it.

Run `alembic upgrade head` again before deploying any later schema change.

## Settings

| setting | reason |
|---|---|
| 1 vCPU, 2 GiB | `main.py` pins one thread per request, so one search uses one core |
| 0 to 1 replicas | sleeps when idle; one is enough for a demo |

## Cost

Prices for North Central US (the same as East US) on 2026-12-22, from the
[Azure retail price API](https://prices.azure.com/api/retail/prices) and the
[Container Apps pricing page](https://azure.microsoft.com/en-us/pricing/details/container-apps/).
Check them again before relying on them.

- Free each month: 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million
  requests. At this size that is about 50 hours of active time.
- After that: about $0.11 per active hour, taken from the $100 credit.
- Busy all month would be about $75.

The credit lasts 12 months. If it runs out and you have not moved to
pay-as-you-go, Azure disables the subscription rather than billing you. Renewal
needs you to still be a student.

## Checks after deploying

```bash
curl -s <URL>/health                                   # {"status":"ok","indexed":14873}
curl -s -o /dev/null -w '%{http_code}\n' <URL>/        # 200
az containerapp logs show -n dormdeals -g dormdeals    # if something is wrong
```

The first request after an idle period is slow. Measure it with
`python backend/src/scripts/measure_cold_start.py <URL>`; results go in
`results/cold_start.md`.
