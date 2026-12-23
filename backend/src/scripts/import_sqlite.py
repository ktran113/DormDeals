"""
One-time copy of the product catalog from the SQLite file into Postgres.

    DATABASE_URL=postgresql://... alembic upgrade head
    DATABASE_URL=postgresql://... python scripts/import_sqlite.py

The SQLite file is opened read-only. Rows are upserted by id, so running it
again is safe. User accounts are not imported, and neither are the CLIP vectors,
which only the offline comparison uses. Everything happens in one transaction
that is committed only if the row and vector counts match the source.
"""

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))  #allow flat imports from src/

from sqlalchemy import func, select, text  # noqa: E402
from sqlalchemy.dialects.postgresql import insert  # noqa: E402

from database import IS_POSTGRES, engine  # noqa: E402
from models import EMBEDDING_DIM, Product  # noqa: E402

SOURCE = Path(__file__).parent.parent.parent / "data" / "dorm_deals.db"
COLUMNS = ["id", "asin", "title", "category", "price", "image_url", "local_image_path",
           "alt_image_urls", "embedding_siglip", "created_at"]
BATCH = 500


def read_products(source):
    """All products as dicts, with vectors checked before anything is written."""
    con = sqlite3.connect(f"{Path(source).resolve().as_uri()}?mode=ro", uri=True)
    try:
        rows = [dict(zip(COLUMNS, values)) for values in
                con.execute(f"SELECT {', '.join(COLUMNS)} FROM products ORDER BY id")]
    finally:
        con.close()

    for row in rows:
        blob = row["embedding_siglip"]
        #empty bytes mark an image that could not be fetched
        row["embedding_siglip"] = blob or None
        if blob and len(blob) != EMBEDDING_DIM * 4:
            raise SystemExit(f"product {row['id']}: the vector has {len(blob) // 4} "
                             f"dimensions, not {EMBEDDING_DIM}. Nothing was imported.")
        if row["created_at"]:
            row["created_at"] = datetime.fromisoformat(row["created_at"])
    return rows


def import_products(source):
    rows = read_products(source)
    if not rows:
        raise SystemExit("the source has no products")
    ids = [row["id"] for row in rows]
    vectors = sum(row["embedding_siglip"] is not None for row in rows)

    with engine.begin() as conn:  #rolls back if anything below raises
        for start in range(0, len(rows), BATCH):
            stmt = insert(Product).values(rows[start:start + BATCH])
            conn.execute(stmt.on_conflict_do_update(
                index_elements=["id"],
                set_={c: stmt.excluded[c] for c in COLUMNS if c != "id"}))

        imported = Product.id.in_(ids)
        got_rows = conn.scalar(select(func.count()).select_from(Product).where(imported))
        got_vectors, smallest, largest = conn.execute(select(
            func.count(Product.embedding_siglip),
            func.min(func.vector_dims(Product.embedding_siglip)),
            func.max(func.vector_dims(Product.embedding_siglip)),
        ).where(imported)).one()

        print(f"products: {len(rows)} in SQLite, {got_rows} in Postgres")
        print(f"vectors:  {vectors} in SQLite, {got_vectors} in Postgres, "
              f"dimensions {smallest} to {largest}")
        if (got_rows, got_vectors) != (len(rows), vectors) or (
                vectors and (smallest, largest) != (EMBEDDING_DIM, EMBEDDING_DIM)):
            raise SystemExit("counts do not match. Nothing was imported.")

        #ids were given explicitly, so move the sequence past them
        conn.execute(text("SELECT setval(pg_get_serial_sequence('products', 'id'), "
                          "(SELECT max(id) FROM products))"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=str(SOURCE), help="SQLite file to read")
    args = ap.parse_args()
    if not IS_POSTGRES:
        raise SystemExit("Set DATABASE_URL to the postgresql:// database to import into.")
    if not Path(args.source).exists():
        raise SystemExit(f"no such file: {args.source}")
    import_products(args.source)


if __name__ == "__main__":
    main()
