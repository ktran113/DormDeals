import os
import tempfile

#set before any app module is imported: the database goes to a temp file so
#tests never touch backend/data/, and auth.py refuses to import without a secret
_db_dir = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{_db_dir.name}/test.db"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-not-used-anywhere-else"
os.environ["HF_HUB_OFFLINE"] = "1"

import faiss  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from database import SessionLocal, engine  # noqa: E402
from models import Base  # noqa: E402


@pytest.fixture
def db():
    assert _db_dir.name in str(engine.url), "refusing to drop tables outside the temp database"
    Base.metadata.create_all(engine)
    session = SessionLocal()
    yield session
    session.close()
    Base.metadata.drop_all(engine)


@pytest.fixture
def client(db):
    #no `with`, so the lifespan and its real model and index loaders never run
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture
def use_index(client):
    """Swap in a small real FAISS index and an encoder that returns a fixed query."""
    def use(vectors, ids, query):
        vectors = np.array(vectors, dtype=np.float32)
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        query = np.array(query, dtype=np.float32)
        main.app.dependency_overrides[main.get_encoder] = lambda: lambda img: query
        main.app.dependency_overrides[main.get_index] = lambda: (index, np.array(ids))
    return use
