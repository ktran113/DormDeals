"""
Test that a database backup can be restored.

Dumps a database running in a local Docker container, restores the dump into a
new scratch database in the same container, compares the row count of every
table and the results of a vector search, then drops the scratch database and
deletes the dump. The source is only read. Writes results/backup_restore.md.

    python backend/src/scripts/check_restore.py --container dormdeals-pg --test-rows

With --test-rows, what is dumped is a second scratch database, not --database:
one migrated to the latest revision, holding a copy of --database's products and
a few made-up users, listings, jobs and the rest, so that every table is tested.
It is dropped afterwards too.

Listing photos are files, not rows, so they are not in the dump.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
RESULT = SRC.parents[1] / "results" / "backup_restore.md"
SCRATCH = "dormdeals_restore_check"
SEEDED = "dormdeals_restore_source"
#invented, in a database that only exists during the test
TEST_ROWS = """
INSERT INTO users (id, email, password, name, created_at) VALUES
 (1, 'seller@example.test', 'not-a-hash', 'Test seller', now()),
 (2, 'buyer@example.test', 'not-a-hash', 'Test buyer', now());
INSERT INTO user_verifications (user_id, email, verified_at) VALUES
 (1, 'seller@example.test', now()), (2, 'buyer@example.test', now());
INSERT INTO email_tokens (id, user_id, token_hash, email, created_at, expires_at) VALUES
 (1, 1, repeat('0', 64), 'seller@example.test', now(), now());
INSERT INTO user_activity (user_id, last_seen_at) VALUES (1, now()), (2, now());
INSERT INTO listings (id, owner_id, title, description, price_cents, condition, area,
                      embedding, created_at, updated_at)
 SELECT 1, 1, 'Test lamp', '', 500, 'good', 'other', embedding_siglip, now(), now()
 FROM products WHERE embedding_siglip IS NOT NULL ORDER BY id LIMIT 1;
INSERT INTO listing_images (id, listing_id, position, key) VALUES (1, 1, 0, 'test.jpg');
INSERT INTO reports (id, listing_id, reporter_id, reason, created_at) VALUES
 (1, 1, 2, 'test', now());
INSERT INTO saved_searches (id, user_id, name, embedding, created_at)
 SELECT 1, 2, 'Test search', embedding, now() FROM listings;
INSERT INTO alert_deliveries (id, user_id, saved_search_id, listing_id, status, created_at)
 VALUES (1, 2, 1, 1, 'sent', now());
INSERT INTO jobs (id, kind, listing_id, status, created_at, run_after) VALUES
 (1, 'embed_listing', 1, 'done', now(), now());
INSERT INTO jobs (id, kind, listing_id, delivery_id, status, created_at, run_after) VALUES
 (2, 'send_alert', 1, 1, 'done', now(), now());
"""
QUERIES = 20  #products whose own vectors are searched for
TOP = 10


def docker(args, container, **options):
    return subprocess.run(["docker", "exec", "-i", container, *args], check=True, **options)


def psql(container, user, db, sql):
    out = docker(["psql", "-U", user, "-d", db, "-X", "-At", "-v", "ON_ERROR_STOP=1", "-c", sql],
                 container, capture_output=True, text=True)
    return out.stdout.splitlines()


def row_counts(run, db):
    tables = run(db, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
    return {t: int(run(db, f'SELECT count(*) FROM "{t}"')[0]) for t in tables}


def searches(run, db, ids):
    """The nearest products to each of these products, as the API would rank them."""
    return [run(db, "SELECT id FROM products WHERE embedding_siglip IS NOT NULL "
                    "ORDER BY embedding_siglip <#> "
                    f"(SELECT embedding_siglip FROM products WHERE id = {int(i)}), id "
                    f"LIMIT {TOP}") for i in ids]


def seed(container, user, source):
    """Make SEEDED: a fully migrated database with the source's products and TEST_ROWS."""
    password = docker(["printenv", "POSTGRES_PASSWORD"], container,
                      capture_output=True, text=True).stdout.strip()
    address = subprocess.run(["docker", "port", container, "5432"], check=True,
                             capture_output=True, text=True).stdout.split()[0]
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=SRC, check=True,
                   env={**os.environ,
                        "DATABASE_URL": f"postgresql://{user}:{password}@{address}/{SEEDED}"})
    #both ends run inside the container, so nothing is written to this machine
    docker(["sh", "-c", 'set -e; pg_dump -U "$0" -d "$1" --data-only -t products '
                        '| psql -q -U "$0" -d "$2" -v ON_ERROR_STOP=1',
            user, source, SEEDED], container, stdout=subprocess.DEVNULL)
    psql(container, user, SEEDED, TEST_ROWS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", default="dormdeals-pg")
    parser.add_argument("--user", default="dormdeals")
    parser.add_argument("--database", default="dormdeals")
    parser.add_argument("--test-rows", action="store_true",
                        help="test a migrated copy of the products with made-up rows")
    parser.add_argument("--dump-dir", help="where the dump is kept while the test runs")
    parser.add_argument("--output", type=Path, default=RESULT)
    args = parser.parse_args()

    def run(db, sql):
        return psql(args.container, args.user, db, sql)

    for name in (SCRATCH, SEEDED):
        if run("postgres", f"SELECT 1 FROM pg_database WHERE datname = '{name}'"):
            raise SystemExit(f"{name} already exists. Drop it yourself if it is not needed.")

    if not args.test_rows:
        check(args, run, args.database)
        return
    run("postgres", f"CREATE DATABASE {SEEDED}")
    try:
        seed(args.container, args.user, args.database)
        check(args, run, SEEDED)
    finally:
        run("postgres", f"DROP DATABASE {SEEDED}")


def check(args, run, database):
    with tempfile.TemporaryDirectory(dir=args.dump_dir) as folder:
        dump = Path(folder) / "backup.dump"
        start = time.monotonic()
        with dump.open("wb") as out:
            docker(["pg_dump", "-U", args.user, "-d", database, "-Fc"], args.container,
                   stdout=out)
        dump_s = time.monotonic() - start
        size = dump.stat().st_size

        run("postgres", f"CREATE DATABASE {SCRATCH}")
        try:
            start = time.monotonic()
            with dump.open("rb") as source:
                docker(["pg_restore", "-U", args.user, "-d", SCRATCH, "--exit-on-error"],
                       args.container, stdin=source)
            restore_s = time.monotonic() - start

            before = row_counts(run, database)
            after = row_counts(run, SCRATCH)
            ids = run(database, "SELECT id FROM products WHERE embedding_siglip IS NOT NULL "
                                     f"ORDER BY md5(id::text) LIMIT {QUERIES}")
            expected = searches(run, database, ids)
            found = searches(run, SCRATCH, ids)
        finally:
            run("postgres", f"DROP DATABASE {SCRATCH}")

    same = sum(a == b for a, b in zip(expected, found))
    passed = before == after and bool(ids) and same == len(ids)
    rows = "\n".join(f"| {t} | {before.get(t, '-')} | {after.get(t, '-')} |"
                     for t in sorted({*before, *after}))
    what = "a local Postgres database"
    if database == SEEDED:
        what = ("a scratch database on local Postgres, migrated to the latest revision, "
                "holding\na copy of the catalog and made-up rows in the other tables (not "
                "real users)")
    args.output.write_text(f"""# Backup and restore test

Written by `backend/src/scripts/check_restore.py`,
{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. **{'Passed' if passed else 'FAILED'}.**

`pg_dump -Fc` of {what}, restored with `pg_restore` into a
new scratch database in the same container, which was then dropped.

| table | rows in the source | rows restored |
|---|---|---|
{rows}

Vector search: the top {TOP} for {len(ids)} products were identical, ids and order, for
{same} of {len(ids)}.

Dump {size / 1e6:.1f} MB, {dump_s:.1f} s to write, {restore_s:.1f} s to restore (one run).

## What this does not show

- No managed database has been backed up or restored: none is set up.
- Listing photos are files on disk, not rows. **They are not in the dump.**
- A table that is empty or missing above has not been tested with data.
- Indexes and constraints are restored by `pg_restore` but were not compared.
""")
    print(args.output.read_text())
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
