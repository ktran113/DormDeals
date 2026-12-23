"""
Test that a database backup can be restored.

Dumps a database running in a local Docker container, restores the dump into a
new scratch database in the same container, compares the row count of every
table and the results of a vector search, then drops the scratch database and
deletes the dump. The source is only read. Writes results/backup_restore.md.

    python backend/src/scripts/check_restore.py --container dormdeals-pg

Listing photos are files, not rows, so they are not in the dump.
"""

import argparse
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

RESULT = Path(__file__).resolve().parents[3] / "results" / "backup_restore.md"
SCRATCH = "dormdeals_restore_check"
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", default="dormdeals-pg")
    parser.add_argument("--user", default="dormdeals")
    parser.add_argument("--database", default="dormdeals")
    parser.add_argument("--dump-dir", help="where the dump is kept while the test runs")
    parser.add_argument("--output", type=Path, default=RESULT)
    args = parser.parse_args()

    def run(db, sql):
        return psql(args.container, args.user, db, sql)

    if run("postgres", f"SELECT 1 FROM pg_database WHERE datname = '{SCRATCH}'"):
        raise SystemExit(f"{SCRATCH} already exists. Drop it yourself if it is not needed.")

    with tempfile.TemporaryDirectory(dir=args.dump_dir) as folder:
        dump = Path(folder) / "backup.dump"
        start = time.monotonic()
        with dump.open("wb") as out:
            docker(["pg_dump", "-U", args.user, "-d", args.database, "-Fc"], args.container,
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

            before = row_counts(run, args.database)
            after = row_counts(run, SCRATCH)
            ids = run(args.database, "SELECT id FROM products WHERE embedding_siglip IS NOT NULL "
                                     f"ORDER BY md5(id::text) LIMIT {QUERIES}")
            expected = searches(run, args.database, ids)
            found = searches(run, SCRATCH, ids)
        finally:
            run("postgres", f"DROP DATABASE {SCRATCH}")

    same = sum(a == b for a, b in zip(expected, found))
    passed = before == after and bool(ids) and same == len(ids)
    rows = "\n".join(f"| {t} | {before.get(t, '-')} | {after.get(t, '-')} |"
                     for t in sorted({*before, *after}))
    args.output.write_text(f"""# Backup and restore test

Written by `backend/src/scripts/check_restore.py`,
{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. **{'Passed' if passed else 'FAILED'}.**

`pg_dump -Fc` of a local Postgres database, restored with `pg_restore` into a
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
- A table that is empty or missing here, such as the listing tables of a
  database not migrated that far, has not been tested with data.
- Indexes and constraints are restored by `pg_restore` but were not compared.
""")
    print(args.output.read_text())
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
