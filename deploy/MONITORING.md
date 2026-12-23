# Monitoring

No hosted monitoring service and nothing that costs money: a daily GitHub
Action, the app's own logs and figures, and a script.

## Is it healthy, and who is using it?

```bash
cd backend/src
python scripts/status.py --url https://the-api     # exits 1 if something is wrong
```

With no `DATABASE_URL` it only checks `/health`, and with neither that nor a
URL it exits 2. With the Postgres URL (read it
with `read -rs DATABASE_URL && export DATABASE_URL`, as in [AZURE.md](AZURE.md))
it also prints the queue and usage counts. Set `TEST_ACCOUNT_EMAILS` to the same
value as on the server, or test accounts are counted.

An admin can get the same from `GET /admin/status` (listings on), with the API's
request figures added. Logging in as an admin needs a verified address, which
needs working email.

**On today's live site** only the health check applies: listings are off and it
runs on SQLite, so there is no queue and there are no usage counts.

## Alerting

`.github/workflows/health.yml` runs daily. It fails when:

- `/health` cannot be reached, is not `ok`, or has nothing indexed
- listings are on and `/health/queue` answers 503: a job has waited more than 60
  minutes, or 3 or more jobs have failed in 24 hours

GitHub tells you by its usual notification for a failed run. Check, in GitHub's
notification settings, that failed Actions runs are emailed to you.

- **An outage can go more than a day unnoticed**: the check is daily, and GitHub
  may start scheduled runs late.
- **GitHub switches scheduled workflows off** in a public repository after 60
  days without activity, such as over a summer. Look at the Actions tab before
  May move-out and switch it back on if needed.
- It only runs from `main`.
- Checking more often wakes the app more often, which uses Azure's free grant and
  then student credit.

## Logs

One JSON object a line. Each request gets a random ID, returned in the
`X-Request-ID` header and logged on the jobs it leads to, the alert jobs
included. A request line has the method, the route template, the status and the
duration. About every 5 minutes of traffic, and on shutdown, a summary line adds
the request count, error rate, p50 and p95.

**The live deployment does not store logs** (`--logs-destination none` in
`deploy.sh`, to avoid a billed log store). They can only be watched as they
happen, so a request ID from last week cannot be looked up:

```bash
az containerapp logs show -n dormdeals -g dormdeals --follow
```

Not logged: tokens, email addresses, photos, query strings or the text of an
error. An error is its type and stack frames, in the log and in
`jobs.last_error`. To see a message, reproduce the fault locally. Uvicorn's
access log is off, because it records query strings and the unsubscribe token is
one. Other libraries' messages are logged without their text arguments, though one
that builds its text before logging it cannot be caught. Python
warnings and anything a library prints directly are not JSON and are not
filtered. What Azure's own ingress records has not been checked.

## The figures

| figure | meaning |
|---|---|
| requests, errors, error_rate, p50_ms, p95_ms | this process only, `/health` left out; percentiles over the last 1,000 requests. **Reset on restart, including scale to zero** |
| queued, running, past_lease | jobs now; `past_lease` were left by a stopped worker |
| oldest_waiting_s | how long the longest-waiting due job has waited |
| failed, failed_24h | jobs given up on |
| emails_sent / emails_delivered | alert emails (verification emails are not counted): the send function accepted it / a mailer that really delivers did. **Delivered stays 0 until there is a mail provider** |
| verified_users | accounts with a proven UMD address |
| active_30d | of those, made a logged-in request in the last 30 days (noted at most once a day) |
| listings, items_sold | those that still exist; deleted ones drop out |
| alerts_sent, alerts_delivered | as for emails, without test accounts |

`queued` to `emails_delivered` include test accounts. Usage counts do not. An
alert about a test account's listing is counted again if that listing is later
deleted.

## Settings

| setting | default | meaning |
|---|---|---|
| `TEST_ACCOUNT_EMAILS` | none | comma-separated; registered or verified address |
| `QUEUE_STUCK_MINUTES` | 60 | keep it well above the worker's schedule |
| `JOB_FAILURE_LIMIT` | 3 | failed jobs in 24 hours |
| `STATS_LOG_SECONDS` | 300 | how often a summary line may be written |
| `QUEUE_CHECK_LIMIT` | 10 | `/health/queue` calls per client address per minute. It is public, and callers from many addresses are not held back |

## Merging and deploying

The pull requests are stacked, each on the branch before it. Merge them in
order, from the phase 1 pull request (#2) to this one. Before each merge, point
it at `main`, and use a merge commit, not squash or rebase, so that the later
branches still share history:

```bash
gh pr edit <number> --base main
gh pr merge <number> --merge
```

**Redeploy the API right after merging** (`deploy/deploy.sh`,
[AZURE.md](AZURE.md)). If Vercel deploys `main` by itself, `privacy.html` is
published first, and until the API is redeployed it describes logging that the
running server does not have.

On Postgres, run `alembic upgrade head` (revision 0004) **before** the new API or
worker starts. On today's SQLite deployment there is nothing to migrate.

Both privacy pages say that accounts are lost on restart when there is no delete
button. **If the live database moves to Postgres with listings still off, that
is no longer true**: change the wording first.

## Backups

`python backend/src/scripts/check_restore.py` dumps the local Postgres, restores
it into a scratch database, compares it and cleans up
([result](../results/backup_restore.md)). It has not been run against a managed
database, and **listing photos are not in a database dump**. Nothing takes
backups on a schedule.

## Before announcing the site

- **A contact address for the project.** The privacy pages point to the
  maintainer's GitHub profile for now. Put a project address in
  `frontend/privacy.html` and `web/src/pages/Privacy.tsx`.
- A way to delete an account on whatever site is live.
