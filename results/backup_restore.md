# Backup and restore test

Written by `backend/src/scripts/check_restore.py`,
2026-12-23 15:15 UTC. **Passed.**

`pg_dump -Fc` of a scratch database on local Postgres, migrated to the latest revision, holding
a copy of the catalog and made-up rows in the other tables (not real users), restored with `pg_restore` into a
new scratch database in the same container, which was then dropped.

| table | rows in the source | rows restored |
|---|---|---|
| alembic_version | 1 | 1 |
| alert_deliveries | 1 | 1 |
| email_tokens | 1 | 1 |
| jobs | 2 | 2 |
| listing_images | 1 | 1 |
| listings | 1 | 1 |
| products | 15062 | 15062 |
| reports | 1 | 1 |
| saved_searches | 1 | 1 |
| user_activity | 2 | 2 |
| user_verifications | 2 | 2 |
| users | 2 | 2 |

Vector search: the top 10 for 20 products were identical, ids and order, for
20 of 20.

Dump 59.5 MB, 6.6 s to write, 1.6 s to restore (one run).

## What this does not show

- No managed database has been backed up or restored: none is set up.
- Listing photos are files on disk, not rows. **They are not in the dump.**
- A table that is empty or missing above has not been tested with data.
- Indexes and constraints are restored by `pg_restore` but were not compared.
