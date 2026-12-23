import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import inspect, text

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
