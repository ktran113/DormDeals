import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

import main
from search import PgvectorSearcher


class FakeIndex:
    ntotal = 7


def test_health_before_the_index_is_loaded(client):
    assert client.get("/health").json() == {"status": "ok", "indexed": 0,
                                            "listings": main.LISTINGS_ENABLED,
                                            "alerts": main.alerts.ENABLED, "alerts_live": False}


def test_startup_loads_model_and_index(db, monkeypatch):
    monkeypatch.setattr(main, "IS_POSTGRES", False)
    loaded = []
    monkeypatch.setattr(main, "load_model", lambda: loaded.append("model"))
    monkeypatch.setattr(main.faiss, "read_index", lambda path: FakeIndex())
    monkeypatch.setattr(main.np, "load", lambda path: [])
    #restored afterwards, so the fake index does not leak into other tests
    monkeypatch.setattr(main, "searcher", None)

    with TestClient(main.app) as client:
        assert loaded == ["model"]
        assert client.get("/health").json() == {"status": "ok", "indexed": 7,
                                                "listings": main.LISTINGS_ENABLED,
                                            "alerts": main.alerts.ENABLED, "alerts_live": False}


def test_startup_needs_no_index_files_on_postgres(db, monkeypatch):
    def fail(path):
        raise AssertionError(f"read {path}")

    monkeypatch.setattr(main, "IS_POSTGRES", True)
    monkeypatch.setattr(main, "load_model", lambda: None)
    monkeypatch.setattr(main.faiss, "read_index", fail)
    monkeypatch.setattr(main, "searcher", None)

    with TestClient(main.app):
        assert isinstance(main.searcher, PgvectorSearcher)


def import_app(code="import main", **env):
    return subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).parent.parent / "backend" / "src",
        capture_output=True, text=True, env={**os.environ, **env})


def test_listings_refuse_to_start_on_sqlite(tmp_path):
    out = import_app(DATABASE_URL=f"sqlite:///{tmp_path}/x.db", LISTINGS_ENABLED="1",
                     ALERTS_ENABLED="0")
    assert out.returncode != 0
    assert "needs a Postgres DATABASE_URL" in out.stderr


def test_listing_routes_are_absent_by_default(tmp_path):
    out = import_app("import main; print(sorted(r.path for r in main.app.routes))",
                     DATABASE_URL=f"sqlite:///{tmp_path}/x.db", LISTINGS_ENABLED="",
                     ALERTS_ENABLED="")
    assert out.returncode == 0, out.stderr
    assert "/search" in out.stdout
    assert all(x not in out.stdout for x in ("/verify", "/listings", "/admin", "/account",
                                                 "/saved-searches", "/unsubscribe"))
