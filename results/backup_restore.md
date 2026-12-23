# Backup and restore test

Written by `backend/src/scripts/check_restore.py`,
2026-12-23 15:00 UTC. **Passed.**

`pg_dump -Fc` of a local Postgres database, restored with `pg_restore` into a
new scratch database in the same container, which was then dropped.

| table | rows in the source | rows restored |
|---|---|---|
| alembic_version | 1 | 1 |
| products | 15062 | 15062 |
| users | 0 | 0 |

Vector search: the top 10 for 20 products were identical, ids and order, for
20 of 20.

Dump 59.5 MB, 6.7 s to write, 1.8 s to restore (one run).

## What this does not show

- No managed database has been backed up or restored: none is set up.
- Listing photos are files on disk, not rows. **They are not in the dump.**
- A table that is empty or missing here, such as the listing tables of a
  database not migrated that far, has not been tested with data.
- Indexes and constraints are restored by `pg_restore` but were not compared.
