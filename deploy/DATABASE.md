# Choosing a managed Postgres

**Nothing is signed up and nothing has been created. Ken picks.** Figures are
from each provider's own pages, fetched 2026-12-23. Check them again before
signing up: free plans change.

| Free plan | Neon | Supabase |
|---|---|---|
| Price | $0 | $0 |
| Storage | 1 GB per project, 20 GB in total | 500 MB database per project |
| Projects | 100 | 2 active |
| Compute | 100 CU-hours per project, autoscaling to 2 CU | shared CPU, 500 MB RAM |
| When idle | scales to zero after 5 minutes; cannot be turned off | paused after 1 week of inactivity |
| Connections | 112 direct at 0.25 CU (a few are reserved); 10,000 pooler clients | 60 direct; 200 pooler clients |
| Egress | 5 GB per project | 5 GB, plus 5 GB cached |
| Postgres 17 | yes (new projects default to 18) | yes |
| Paid plan | usage-based, no monthly minimum | from $25 a month |

The catalog took 75 MB in a local database after a fresh import, so both free
plans have room and the expected cost is $0 a month.

## Things that differ for this app

- **Connection strings.** The API keeps at most 10 connections (`database.py`),
  well under either cap. Run migrations and the import over a direct or
  session-mode connection.
- **Prepared statements.** psycopg 3 prepares a query automatically once it has
  repeated a few times, and its documentation says a pooler is incompatible with
  that unless it declares otherwise. Neon's pooler (transaction mode) says it
  supports protocol-level prepared statements. Supabase's shared pooler in
  transaction mode (port 6543) does not: **use session mode (port 5432)**. A
  transaction pooler without that support would need
  `connect_args={"prepare_threshold": None}` in `database.py`.
- **IPv4.** On Supabase Free the direct connection is IPv6 only, so use the
  session pooler.
- **Region.** The API runs on Azure in North Central US. Neon no longer accepts
  new projects in its Azure regions, so it would be an AWS US region.
- **Not measured.** All timings in `results/` are against Postgres on the same
  machine as the API. Network time to a managed database, and the delay while a
  sleeping one wakes, have not been measured.

## Recommendation

Neon: more storage, and it wakes by itself on the next connection.

## Sources

- https://neon.com/pricing
- https://neon.com/docs/connect/connection-pooling
- https://neon.com/docs/postgresql/postgres-version-policy
- https://neon.com/docs/introduction/regions
- https://supabase.com/pricing
- https://supabase.com/docs/guides/platform/compute-and-disk
- https://supabase.com/docs/guides/database/connecting-to-postgres
- https://supabase.com/docs/guides/platform/upgrading
- https://www.psycopg.org/psycopg3/docs/advanced/prepare.html
