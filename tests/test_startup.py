from fastapi.testclient import TestClient

import main
from search import PgvectorSearcher


class FakeIndex:
    ntotal = 7


def test_health_before_the_index_is_loaded(client):
    assert client.get("/health").json() == {"status": "ok", "indexed": 0}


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
        assert client.get("/health").json() == {"status": "ok", "indexed": 7}


def test_startup_needs_no_index_files_on_postgres(db, monkeypatch):
    def fail(path):
        raise AssertionError(f"read {path}")

    monkeypatch.setattr(main, "IS_POSTGRES", True)
    monkeypatch.setattr(main, "load_model", lambda: None)
    monkeypatch.setattr(main.faiss, "read_index", fail)
    monkeypatch.setattr(main, "searcher", None)

    with TestClient(main.app):
        assert isinstance(main.searcher, PgvectorSearcher)
