import hashlib
import sqlite3

import numpy as np
import pytest
from sqlalchemy import text

from conftest import pad, postgres_only
from database import engine
from models import Product, User
from scripts import import_sqlite

pytestmark = postgres_only

VECTOR = pad([0.6, 0.8]).tobytes()


def make_source(path, vector=VECTOR):
    """An old-style SQLite file: a vector, a failed-fetch marker, a NULL, a user."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)")
    con.execute("INSERT INTO users VALUES (1, 'old@umd.edu')")
    con.execute(f"CREATE TABLE products ({', '.join(import_sqlite.COLUMNS)}, embedding)")
    sql = (f"INSERT INTO products ({', '.join(import_sqlite.COLUMNS)}) "
           f"VALUES ({', '.join('?' * len(import_sqlite.COLUMNS))})")
    for pid, blob in [(3, vector), (5, b""), (9, None)]:
        con.execute(sql, (pid, f"asin{pid}", f"item {pid}", "Electronics", 9.5, "url",
                          None, "[]", blob, "2026-08-01 12:30:00.000001"))
    con.commit()
    con.close()
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_import_is_rerunnable_and_leaves_the_source_alone(db, tmp_path):
    source = make_source(tmp_path / "old.db")
    before = digest(source)

    import_sqlite.import_products(source)
    import_sqlite.import_products(source)

    assert digest(source) == before
    assert db.query(Product).count() == 3
    assert db.query(User).count() == 0
    product = db.get(Product, 3)
    assert np.frombuffer(product.embedding_siglip, np.float32)[:2] == pytest.approx([0.6, 0.8])
    assert (product.title, product.price) == ("item 3", 9.5)
    assert product.created_at.microsecond == 1
    assert db.get(Product, 5).embedding_siglip is None

    #the sequence has moved past the imported ids
    new = Product(title="new")
    db.add(new)
    db.commit()
    assert new.id == 10


def test_wrong_dimension_imports_nothing(db, tmp_path):
    source = make_source(tmp_path / "old.db", vector=np.zeros(512, np.float32).tobytes())
    with pytest.raises(SystemExit, match="512 dimensions"):
        import_sqlite.import_products(source)
    assert db.query(Product).count() == 0


def test_a_count_mismatch_imports_nothing(db, tmp_path):
    source = make_source(tmp_path / "old.db")
    #a database that silently loses one row
    with engine.begin() as conn:
        conn.execute(text("CREATE FUNCTION skip_row() RETURNS trigger LANGUAGE plpgsql "
                          "AS 'BEGIN RETURN NULL; END'"))
        conn.execute(text("CREATE TRIGGER skip_row BEFORE INSERT ON products FOR EACH ROW "
                          "WHEN (NEW.id = 9) EXECUTE FUNCTION skip_row()"))
    try:
        with pytest.raises(SystemExit, match="counts do not match"):
            import_sqlite.import_products(source)
        assert db.query(Product).count() == 0
    finally:
        db.rollback()
        with engine.begin() as conn:
            conn.execute(text("DROP FUNCTION skip_row() CASCADE"))
