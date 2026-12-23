# Student listings

**Not ready for the live site.** The routes are only registered when
`LISTINGS_ENABLED=1`, which also needs a Postgres `DATABASE_URL` (the server
refuses to start on SQLite). Without it, the site behaves as before.

So far: email verification, listings with photos, browsing. Not yet built:
embedding new listings so they appear in search, reports, admin and account
deletion.

## Try it locally

With Postgres migrated (`alembic upgrade head` from `backend/src/`), set
`LISTINGS_ENABLED=1` and start the API. The endpoints are listed at `/docs`.

Register with a `@umd.edu` or `@terpmail.umd.edu` address, call
`POST /verify/request`, copy the code from the server's output and send it to
`POST /verify`, logged in as the same account.

| setting | default | meaning |
|---|---|---|
| `LISTINGS_ENABLED` | off | `1` registers the listing and verification routes |
| `PHOTO_DIR` | `backend/uploads/` | where photos are kept; refused inside `backend/data/` |
| `LOGIN_FAILURE_LIMIT` | 10 | failed logins per client address in 15 minutes |
| `EMAIL_SEND_LIMIT` | 3 | verification emails per address, and per client, in an hour |

The login limit applies with or without listings.

## What is missing before this can go live

- **No email is delivered.** `send_email` in `backend/src/mailer.py` only prints
  the message, including the live verification code, to the server log. Anyone
  who can read the log can verify any account.
- **Photos are stored on local disk.** PLAN.md asks for object storage; this is a
  deviation that Ken still has to approve. A container's disk is emptied on
  restart, so photos would be lost while their listings stayed.
- **No managed Postgres** has been chosen ([DATABASE.md](DATABASE.md)).

## Known weaknesses

- Registration does not prove an address, so someone can register another
  student's address first. They cannot verify it without reading that inbox, but
  the owner cannot register it again, and there is no password reset. The owner
  can still verify a `+tag` variant of the address.
- Rate limits are kept in memory: they reset on restart, and they assume one
  replica. The client address is taken from the last `X-Forwarded-For` entry,
  which can be forged if no proxy sits in front. Behind Azure's ingress this
  has not been checked.
- A crash just after deleting a listing can leave its photo files behind.
- An upload is read into temporary storage before its size is checked, as for
  `/search`.
- Re-encoding drops the colour profile, so some phone photos may look slightly
  less saturated.
