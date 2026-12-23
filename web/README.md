# DormDeals web app

The typed React frontend that is meant to replace `../frontend/`. **It is not
live.** The site on Vercel is still built from `frontend/`.

## Run it

Needs Node 22.12 or newer.

```bash
# terminal 1: the API, told to accept this origin
cd backend/src
ALLOWED_ORIGINS=http://localhost:5173 uvicorn main:app --reload

# terminal 2
cd web
npm ci
npm run dev        # http://localhost:5173
```

`.env.development` points the dev server at `http://localhost:8000`. Open the
page on the same computer: from a phone, "localhost" is the phone.

The listing screens appear only when the API runs with `LISTINGS_ENABLED=1` on
Postgres, with the worker running ([../deploy/LISTINGS.md](../deploy/LISTINGS.md)).

Saved searches appear when the API also runs with `ALERTS_ENABLED=1`
([../deploy/ALERTS.md](../deploy/ALERTS.md)). The landing page mentions alerts
only when `/health` reports `alerts_live`, which needs a real mailer.

## Check it

```bash
npm run typecheck
npm test            # component tests with a fake API
npm run check:types # the generated types match openapi.json
TEST_DATABASE_URL=postgresql://.../dormdeals_test PYTHON=../.venv/bin/python npm run e2e
```

`npm run e2e` uses your installed Google Chrome. It **drops every table** in
`TEST_DATABASE_URL`, and refuses a database whose name does not end in `_test`.
It uses a fake encoder, so it tests the wiring, not search quality.

## When the API changes

```bash
python backend/src/scripts/export_openapi.py   # from the repo root
cd web && npm run types
```

CI fails if you skip either step: a Python test compares `openapi.json` with the
app, and the web job compares `src/api/schema.d.ts` with `openapi.json`.

## How the search page works

[`src/pages/Search.tsx`](src/pages/Search.tsx), top to bottom.

- **`search(photo)`** is a plain async function. It builds a `FormData`, calls
  `POST /search?grouped=true` through the typed client and returns
  `{listings, catalog}`. A server from before listings returns a bare list, so it
  wraps that.
- **Local state** (`useState`) is what only this page knows: the chosen photo and
  whether something is being dragged over it. Calling `setPhoto` makes React run
  `Search` again (a **re-render**) and update what changed on screen.
- **Server state** is what came back from the API. `useMutation` holds it, with
  `isPending`, `error` and `data`, so there are no hand-written "loading" flags to
  keep in step. A *mutation* is a request you start yourself; a *query*
  (`useQuery`, as in `api/health.ts`) runs by itself and is cached under a key.
- **A ref** (`useRef`) points at a DOM element without re-rendering: here the
  hidden file input, which the "Choose photo" button clicks so that it works from
  the keyboard.
- **An effect** (`useEffect`) does something outside React and cleans it up.
  `useObjectUrl` creates the preview URL and frees it; `useSlow` starts the timer
  behind the "waking the server" message.
- The page never waits for `/health`: search works while the server is waking.
- React inserts text as text, so a listing title containing `<script>` is shown,
  not run. Nothing here uses `dangerouslySetInnerHTML`.

## Where things are

| | |
|---|---|
| `src/api/` | API address, typed client, generated types |
| `src/auth/` | the login token; all token handling is in `session.ts` |
| `src/components/` | layout, guards, listing form and card |
| `src/pages/` | one file per screen. `MyListings.tsx` is a stub for Ken |

## Where the login token should live

The site and the API are on different sites (`vercel.app` and
`azurecontainerapps.io`). A token lasts 30 days.

| option | for | against |
|---|---|---|
| **A. Bearer token in `localStorage`** (today, and what this app does) | works across the two origins; no CSRF; no backend change | any script injected into the page could read it |
| B. Bearer token in memory only, or in `sessionStorage` | works across the two origins; no CSRF; the token does not outlive a reload (memory) or the tab (`sessionStorage`) | logging in often; injected script can still use it while the page is open |
| C. `httpOnly` cookie sent straight to Azure | script cannot read it | a third-party cookie between these two sites; Safari blocks those, so login would break |
| D. `httpOnly` cookie through a Vercel rewrite to the API | one origin; script cannot read it | needs CSRF protection; the API's per-client rate limits would see Vercel's addresses, not students'; Vercel's limits on proxied uploads have not been checked |
| E. Short access token plus refresh token | a stolen access token dies quickly | much more code, and the refresh token still has to live somewhere |

**Recommendation: A for now.** A and B both work across these two origins
without new backend work; A keeps people logged in, and React's escaping removes
the usual way script gets injected. Shortening the 30 days (one line in `backend/src/auth.py`)
is a cheap extra. **Ken chooses**; a change stays inside `src/auth/session.ts`,
`src/api/client.ts` and the API.

## Switching the live site to this app

Do these in order. The live site keeps working until step 3.

1. Ken writes "my listings" and it is reviewed.
2. Merge the pull requests for phases 2 to 4 into `main`, in order.
3. In Vercel: Project Settings, Build and Deployment, set **Root Directory** to
   `web`, then redeploy. Doing this before `web/` is on `main` makes builds fail.
   Nothing else needs changing there: `vercel.json` overrides the project's
   framework, install, build and output settings, which were set for plain files
   ([Vercel's reference](https://vercel.com/docs/project-configuration/vercel-json)),
   and `package.json` picks Node 22. This has not been tried on Vercel: check the
   build log shows `vite build`.
4. On the live URL, check search with a sample and your own photo, register, log
   in, and reload `/search`. Listing screens stay hidden until the API has
   listings switched on. Rolling back is setting Root Directory to `frontend`.
5. Only then delete `frontend/`, in a separate pull request. These still use it
   and must change in the same pull request:
   - `backend/src/main.py` mounts it at `/`
   - `deploy/Dockerfile` and `deploy/prepare_deploy.py` copy it
   - `deploy/AZURE.md` expects `/` on the API to answer 200

   Decide then whether the API should serve any frontend. `/listings`, `/login`
   and `/register` are both API paths and pages of this app, so serving both from
   one origin would mean renaming one set. Not serving it is simpler.

## Suggested: a Content-Security-Policy

Not added, because it could not be checked against the real site: the API
address, the catalog's image hosts and Vercel's preview toolbar only exist there,
and a wrong policy breaks the page without failing any test here. It would limit
what an injected script could load or send, which matters for a token in
`localStorage`. A starting point for `headers` in `vercel.json`, **untested**:

```
default-src 'self';
connect-src 'self' https://dormdeals.blackriver-6a1c1f8e.northcentralus.azurecontainerapps.io;
img-src 'self' blob: https:;
style-src 'self' https://fonts.googleapis.com;
font-src https://fonts.gstatic.com;
object-src 'none'; base-uri 'self'; frame-ancestors 'none'
```

Try it first as `Content-Security-Policy-Report-Only` and watch the browser
console on the live site.

## Known gaps

- "My listings" is not built.
- Checked at 360px width and by keyboard in desktop Chrome. **Not tried on a real
  phone**, in Safari or Firefox, or with a screen reader.
- There is no admin screen; use `/docs` on the API.
- No email is delivered yet. Locally, verification needs the code that the API
  prints when it runs with `MAIL_TO_CONSOLE=1`.
- Listing photos cannot be changed after posting.
- A stolen 30-day token stays valid; logging out only forgets it in this browser.
- The API address is written in `src/api/config.ts`. Vercel preview deployments
  are not in the API's `ALLOWED_ORIGINS`, so search fails on them.
