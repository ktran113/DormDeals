# Match alerts

**Not on the live site, and not ready to be.** No email provider is chosen, so
nothing is delivered. A user saves a photo search; when a student posts a
matching item, they are owed one email. Until a provider is set up, the screens
say that no email is sent, and a delivery marked `sent` in the database means
only that the send function was called.

## Try it locally

Set up listings first ([LISTINGS.md](LISTINGS.md)), then give the API **and the
worker** the same settings:

```bash
export LISTINGS_ENABLED=1 ALERTS_ENABLED=1
export PUBLIC_API_URL=http://localhost:8000    # where unsubscribe links point
export PUBLIC_SITE_URL=http://localhost:5173   # web/, where listing links point
export MAIL_TO_CONSOLE=1                       # print emails; local use only
```

With `ALLOWED_ORIGINS=http://localhost:5173` on the API, run `web/`, save a
search from the search page with one verified account, and post a similar item
with another. The worker prints the email instead of sending it.

The API and the worker refuse to start with `ALERTS_ENABLED=1` unless listings
are on, both URLs are set and `JWT_SECRET_KEY` is set. **The API and the worker
need the same secret**: the worker signs unsubscribe links and the API checks
them. A worker with alerts off needs no secret. Migrate first: `alembic upgrade head`. A worker
without `ALERTS_ENABLED` matches nothing, and drops any email already queued.

| setting | default | meaning |
|---|---|---|
| `ALERTS_ENABLED` | off | `1` registers the routes and makes the worker match |
| `PUBLIC_API_URL` | none | the API's address, used in emails |
| `PUBLIC_SITE_URL` | none | the new frontend's address, used in emails |
| `ALERT_DAILY_LIMIT` | 5 | alert emails per person in 24 hours; `0` sends none |
| `SAVE_SEARCH_LIMIT` | 20 | saves per account per hour; `0` turns the limit off |

An account can keep 5 saved searches, switched off ones included.

## What happens

1. The transaction that makes a listing searchable also records who it matches,
   with one `send_alert` job for each. A match needs a score of at least 0.825
   ([how it was chosen](../results/alert_threshold.md)), a price within the
   search's maximum, and a verified recipient who is not the owner.
2. Each person gets at most one email about a listing, for their closest search.
   The database enforces it.
3. Before sending, the worker checks again that the listing is for sale and not
   hidden, the price still fits, the search is on and the recipient verified. It
   takes a place in the daily limit; an alert over the limit is dropped. An
   email that is dropped after an attempt keeps its place, as it may have arrived.
4. A temporary failure is retried 5 times with doubling delays, about 7.5 minutes
   in all. `PermanentEmailError` stops at once.
5. The email goes to the verified address. It carries the title, price and a link,
   not the seller's details.

**Only the photo's vector is stored**, not the photo.

## Why an email can still arrive twice

The job is *at-least-once*. If the worker dies, or the reply is lost, after the
provider has accepted an email and before that is written down, the retry sends
it again. No database transaction can include the send. Each delivery has an
idempotency key (`alert-<id>`) that a provider with that feature can use to drop
the repeat; Gmail has none.

## Unsubscribing

Every email has a link and the `List-Unsubscribe` and `List-Unsubscribe-Post`
headers. Both turn off all of that account's saved searches, without a login.
Opening the link only shows a button, because mail scanners open links. One-click
in a mail app needs `PUBLIC_API_URL` to be `https`, and providers generally
require the message to be DKIM-signed; neither has been tried.

The link is signed with a key derived from `JWT_SECRET_KEY`. **Changing that
secret breaks the unsubscribe links in emails already sent.** It never expires.

## Before this can go live

- Everything [LISTINGS.md](LISTINGS.md) lists for listings.
- **An email provider** (compared under *Email* there). Replace `send_email` in
  `backend/src/mailer.py`, keep any secret in an env var, and set
  `DELIVERS = True`. Only then does the landing page mention alerts.
- Send one real alert to a `umd.edu` inbox and try both ways of unsubscribing.
  The requirement "one email to another account" has only been shown up to the
  call to the send function ([delay](../results/alert_delay.md)).

## Known weaknesses

- The threshold was measured on Amazon photos, which may not represent student
  photos. At it, about a third of same-product pairs matched.
- Only a listing's first photo is matched, once, when it is first processed. A
  search saved afterwards, or a later price drop, sends nothing.
- A scheduled worker delays both the match and any retry by its interval.
- An email that fails 5 times with a temporary error is not sent. It still counts
  towards that day's limit, because it may have arrived.
- One person with two verified accounts is treated as two people, and can be
  alerted about their other account's listing.
- Listing titles are written by strangers and appear in the email.
- The unsubscribe token is part of the address, so server access logs contain it.
- Matching compares a listing with every active saved search.
