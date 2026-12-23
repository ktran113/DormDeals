# Student listings

**Not on the live site.** The listing, verification, report, admin and account
routes are only registered when `LISTINGS_ENABLED=1`, which also needs a
Postgres `DATABASE_URL` (the server refuses to start on SQLite). Without it the
site behaves as before, apart from the login and search limits below.

## Try it locally

With Postgres migrated (`alembic upgrade head` from `backend/src/`), set
`LISTINGS_ENABLED=1` and `MAIL_TO_CONSOLE=1`, start the API, and in a second terminal start the worker
with the same `DATABASE_URL` and `PHOTO_DIR`:

```bash
cd backend/src
python worker.py          # polls; `python worker.py --drain` runs once and exits
```

The endpoints are listed at `/docs`. Register with a `@umd.edu` or
`@terpmail.umd.edu` address, call `POST /verify/request`, copy the code from the
server's output (printed only because of `MAIL_TO_CONSOLE=1`) and send it to `POST /verify`, logged in as the same account.

A new listing is searchable once the worker has embedded its first photo
(`search_state`, shown to the owner, goes from `processing` to `searchable`, or
`failed` after five attempts). `POST /search?grouped=true` returns
`{"listings": [...], "catalog": [...]}`; without it, the catalog list as before.
There is no retry button for a failed listing: delete it and post it again.

Editing a listing changes its title, description, price, condition and area.
**Photos cannot be changed**; delete the listing and post it again.

## Settings

| setting | default | meaning |
|---|---|---|
| `LISTINGS_ENABLED` | off | `1` registers the listing routes |
| `MAIL_TO_CONSOLE` | off | `1` prints emails, with addresses and live codes, for local development. Never set it on a server |
| `PHOTO_DIR` | `backend/uploads/` | photo storage; refused inside `backend/data/` |
| `ADMIN_EMAILS` | none | comma-separated; applies to accounts that verified one |
| `LOGIN_FAILURE_LIMIT` | 50 | failed logins per client address in 15 minutes |
| `SEARCH_LIMIT` | 300 | searches per client address per minute |
| `POST_LIMIT` | 20 | listing posts per account per hour, refused ones included |
| `EMAIL_ACCOUNT_LIMIT` | 3 | verification emails per account per hour |
| `EMAIL_ADDRESS_LIMIT` | 10 | per inbox per hour, for accounts using another spelling of it (+tag, capitals) |
| `EMAIL_CLIENT_LIMIT` | 30 | verification emails per client address per hour |

`0` turns a limit off. The login and search limits apply with or without
listings. Limits per client address are generous because a campus network puts
many students behind one address.

## Check the client address after deploying

The limits take the client's address from the **last** entry of
`X-Forwarded-For`, on the assumption that Azure's ingress appends it. **That has
not been verified on Azure.** It can be checked once this code is deployed, with
or without listings:

```bash
az containerapp update -n dormdeals -g dormdeals --set-env-vars LOGIN_FAILURE_LIMIT=3
for i in 1 2 3 4; do
  curl -s -o /dev/null -w '%{http_code}\n' <URL>/login \
    -H "X-Forwarded-For: 198.51.100.$i" -H 'Content-Type: application/json' \
    -d '{"email":"nobody@umd.edu","password":"wrong"}'
done
```

1. Expect `401 401 401 429`. Four `401`s mean a forged header gets a fresh
   allowance, so the last entry is not the address Azure saw.
2. Straight afterwards, try a wrong password on the site's login page from a
   phone on mobile data. Expect "Invalid email or password". "Too many
   attempts" means every client is being counted as one.
3. Remove the setting:
   `az containerapp update -n dormdeals -g dormdeals --remove-env-vars LOGIN_FAILURE_LIMIT`

## Before this can go live

- **A managed Postgres** ([DATABASE.md](DATABASE.md)). Replace
  `JWT_SECRET_KEY` when moving to it, as [AZURE.md](AZURE.md) describes.
- **Object storage.** Photos are on local disk. PLAN.md asks for object storage;
  this is a deviation that Ken still has to approve. A container's disk is
  emptied on restart, and a worker in another container cannot see the API's
  disk, so this is needed before any hosted worker.
- **Real email.** `send_email` in `backend/src/mailer.py` delivers nothing, so
  nobody can verify an account. With `MAIL_TO_CONSOLE=1` it prints the message,
  **including the live verification code**, and anyone who can read the log can
  then verify any account.
- **Somewhere to run the worker.**

Nothing below has been signed up for. Figures are from the linked pages, fetched
2026-12-23; check them again before relying on them.

## Worker hosting

On Azure Container Apps, at 1 vCPU and 2 GiB in North Central US:

| | scheduled job | always-on worker | HTTP trigger on the API |
|---|---|---|---|
| Delay before searchable | up to the interval, plus start-up | seconds | seconds, if the API is awake |
| Billing | active rate while each run lasts | all month | the API's own request time |
| Extra code | none (`--drain`) | none | a protected endpoint, not built |
| Also needs | object storage | object storage | something to call it, and to retry |

- Rates: $0.000024 per vCPU-second and $0.000003 per GiB-second when active;
  $0.000003 for each when idle. Free each month, per subscription: 180,000
  vCPU-seconds and 360,000 GiB-seconds, which the API also uses.
- **Always-on**, by arithmetic for 30 days before the free grant: about $23 if
  it always counted as idle, about $78 if always active. Idle means under 0.01
  vCPU; whether a polling worker stays under that has not been measured.
- **Scheduled**, every 15 minutes: 2,880 runs a month, and each 10 seconds of
  run length costs about $0.86 beyond the free grant. Run length on Azure has
  not been measured.
- **A free database plan matters here.** Neon's free plan has 100 CU-hours a
  month and sleeps after 5 idle minutes ([DATABASE.md](DATABASE.md)). Polling
  every second never lets it sleep: at 0.25 CU that is about 182 CU-hours, over
  the allowance. A job every 5 minutes does the same. Every 15 minutes keeps it
  awake roughly a third of the time, about 61 CU-hours before real traffic.
- Container Apps does not give an app that has scaled to zero any CPU, so a
  background loop inside the API would not be reliable.

**Recommendation:** a scheduled job every 15 minutes. It is the cheapest and
needs no new code, at the price of a wait of up to 15 minutes. If that is too
slow for students, the HTTP trigger is the next thing to build. **Ken chooses.**

Sources: [Container Apps pricing](https://azure.microsoft.com/en-us/pricing/details/container-apps/),
[Azure retail price API](https://prices.azure.com/api/retail/prices).

## Object storage

| | free | beyond that |
|---|---|---|
| Cloudflare R2 | 10 GB-month, 1 million writes, 10 million reads, free egress | $0.0185 per GB-month (see below) |
| Supabase Storage | 1 GB, 5 GB egress; project pauses after a week idle | paid plan |
| Azure Blob, Hot LRS | none found; would use student credit | $0.0208 per GB-month, $0.05 per 10,000 writes, $0.004 per 10,000 reads |

R2's page says its Standard storage price is rising from $0.015 to $0.0185, and
that existing pay-as-you-go subscriptions keep the old rate until 2027-03-15. A
new one would pay $0.0185.

**Recommendation:** R2 for the free allowance, **if it can be enabled without a
payment method**. Its pricing page does not say, so check that first; otherwise
Azure Blob, on the credit that cannot bill you. Either needs a new class with
`save`, `path` and `delete` replaced in `photos.py`, and the two places that
read a file path changed to read bytes.

Sources: [R2 pricing](https://developers.cloudflare.com/r2/pricing/),
[Supabase pricing](https://supabase.com/pricing),
[Azure retail price API](https://prices.azure.com/api/retail/prices). Azure Blob
egress charges were not looked up.

## Email

Match alerts use the same `send_email`: see [ALERTS.md](ALERTS.md).

- **Resend:** free plan of 3,000 a month and 100 a day. It only sends to your
  own address until you verify a domain you own, and **a domain costs money**.
- **Gmail with an app password:** no domain needed; up to 500 emails a day. Needs
  2-Step Verification on a personal (not school) account, ideally one made for
  this. Google advises against app passwords where it can be avoided, and mail
  from a Gmail address may look less trustworthy.
- **Azure Communication Services:** not available. Microsoft says new customers
  cannot sign up for its retiring services from 2026-10-23, and the warning is
  on its email pages.

**Recommendation:** Gmail for a small first launch, since it is the only one
here that costs nothing without owning a domain. Delivery to `umd.edu` inboxes
has not been tested with either.

Sources: [Resend pricing](https://resend.com/pricing),
[Resend without a domain](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain),
[Gmail limits](https://support.google.com/mail/answer/22839),
[app passwords](https://support.google.com/accounts/answer/185833),
[Azure email domains](https://learn.microsoft.com/en-us/azure/communication-services/concepts/email/email-domain-and-sender-authentication).

## Known weaknesses

- Registration does not prove an address, so someone can register another
  student's address first. They cannot verify it without reading that inbox, but
  the owner cannot register it again, and there is no password reset. The owner
  can still verify a `+tag` variant of the address.
- One student with both a `umd.edu` and a `terpmail.umd.edu` address can verify
  two accounts. It is not certain the two are the same mailbox, so they are not
  merged.
- Rate limits are kept in memory: they reset on restart, including scale to
  zero, and they assume one replica.
- The owner of a hidden listing can delete it and post it again. Hiding does not
  ban anyone, and admins cannot see a hidden listing's photos.
- The report list shows the newest 100 and has no way to dismiss one.
- Deleting an account asks for no password, so anyone holding its 30-day token
  can do it. It cannot be undone.
- A crash just after deleting a listing or account can leave photo files behind.
- An upload is read into temporary storage before its size is checked, as for
  `/search`. Posting checks the login first.
- Re-encoding drops the colour profile, so some phone photos may look slightly
  less saturated.
