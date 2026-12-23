import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from conftest import pad, postgres_only
from database import engine
from models import Product

SRC = Path(__file__).parent.parent / "backend" / "src"


def run(code, url):
    return subprocess.run([sys.executable, *code], cwd=SRC, capture_output=True, text=True,
                          env={**os.environ, "DATABASE_URL": url})


@pytest.mark.parametrize("url", ["postgres://u:p@localhost/x", "postgresql://u:p@localhost/x"])
def test_provider_urls_use_psycopg_3(url):
    out = run(["-c", "import database; print(database.engine.url.drivername)"], url)
    assert out.stdout.strip() == "postgresql+psycopg"


def test_alembic_refuses_sqlite(tmp_path):
    path = tmp_path / "x.db"
    out = run(["-m", "alembic", "upgrade", "head"], f"sqlite:///{path}")
    assert out.returncode != 0
    assert "Migrations are for Postgres" in out.stderr
    assert not path.exists()


def test_embedding_bytes_round_trip(db):
    stored = (pad([0.1, -0.7]) / 3).tobytes()
    db.add(Product(id=1, title="a", embedding_siglip=stored))
    db.commit()
    db.expire_all()
    assert db.get(Product, 1).embedding_siglip == stored


@postgres_only
def test_failed_fetch_marker_is_null_on_postgres(db):
    db.add(Product(id=1, title="a", embedding_siglip=b""))
    db.commit()
    assert db.query(Product.id).filter(Product.embedding_siglip.is_(None)).count() == 1


@postgres_only
def test_wrong_dimension_is_refused(db):
    db.add(Product(id=1, title="a",
                   embedding_siglip=np.zeros(512, dtype=np.float32).tobytes()))
    with pytest.raises(Exception, match="768"):
        db.commit()


def test_sqlite_gets_only_the_tables_the_live_site_has(tmp_path):
    path = tmp_path / "x.db"
    out = run(["-c", "import database; database.init_db()"], f"sqlite:///{path}")
    assert out.returncode == 0, out.stderr
    with sqlite3.connect(path) as con:
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert names == {"users", "products"}


@postgres_only
def test_migrated_schema_enforces_listing_rules():
    url = os.environ["TEST_DATABASE_URL"]
    assert not inspect(engine).has_table("products"), "needs the empty test database"
    good = {"title": "Lamp", "description": "", "price_cents": 500, "condition": "good",
            "area": "other", "status": "active"}
    bad = [{"title": "  "}, {"title": "x" * 101}, {"description": "x" * 2001},
           {"price_cents": -1}, {"price_cents": 1_000_001}, {"condition": "broken"},
           {"area": "1 Main St"}, {"status": "gone"}]
    insert = text(
        "INSERT INTO listings (owner_id, title, description, price_cents, condition, area, "
        "status, created_at, updated_at) VALUES (1, :title, :description, :price_cents, "
        ":condition, :area, :status, now(), now())")
    try:
        out = run(["-m", "alembic", "upgrade", "head"], url)
        assert out.returncode == 0, out.stderr
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO users (id, email, password, name) "
                              "VALUES (1, 'a@umd.edu', 'x', 'A')"))
            conn.execute(insert, good)
        for change in bad:
            with pytest.raises(IntegrityError), engine.begin() as conn:
                conn.execute(insert, {**good, **change})
    finally:
        out = run(["-m", "alembic", "downgrade", "base"], url)
    assert out.returncode == 0, out.stderr


@postgres_only
def test_migration_builds_the_schema_and_can_be_undone():
    url = os.environ["TEST_DATABASE_URL"]
    assert not inspect(engine).has_table("products"), "needs the empty test database"
    try:
        out = run(["-m", "alembic", "upgrade", "head"], url)
        assert out.returncode == 0, out.stderr
        with engine.connect() as conn:
            storage = conn.scalar(text(
                "SELECT attstorage FROM pg_attribute WHERE attname = 'embedding_siglip' "
                "AND attrelid = 'products'::regclass"))
        assert storage == "p"  #inline, not moved out of the table
    finally:
        out = run(["-m", "alembic", "downgrade", "base"], url)
    assert out.returncode == 0, out.stderr
    assert not inspect(engine).has_table("products")
