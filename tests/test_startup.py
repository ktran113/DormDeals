from fastapi.testclient import TestClient

import main


class FakeIndex:
    ntotal = 7


def test_health_before_the_index_is_loaded(client):
    assert client.get("/health").json() == {"status": "ok", "indexed": 0}


def test_startup_loads_model_and_index(db, monkeypatch):
    loaded = []
    monkeypatch.setattr(main, "load_model", lambda: loaded.append("model"))
    monkeypatch.setattr(main.faiss, "read_index", lambda path: FakeIndex())
    monkeypatch.setattr(main.np, "load", lambda path: [])
    #restored afterwards, so the fake index does not leak into other tests
    monkeypatch.setattr(main, "faiss_index", None)
    monkeypatch.setattr(main, "id_map", None)

    with TestClient(main.app) as client:
        assert loaded == ["model"]
        assert client.get("/health").json() == {"status": "ok", "indexed": 7}
