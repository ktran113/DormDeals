import os
import tempfile

#set before any app module is imported: the database goes to a temp file so
#tests never touch backend/data/, and auth.py refuses to import without a secret.
#TEST_DATABASE_URL runs the same tests on Postgres. It is deliberately not
#DATABASE_URL, so a .env pointing at a real database is never used here.
_db_dir = tempfile.TemporaryDirectory()
_test_url = os.getenv("TEST_DATABASE_URL")
if _test_url and not _test_url.split("?")[0].endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must name a database ending in _test: "
                       "the tests drop every table in it")
os.environ["DATABASE_URL"] = _test_url or f"sqlite:///{_db_dir.name}/test.db"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-not-used-anywhere-else"
os.environ["HF_HUB_OFFLINE"] = "1"
#listings need Postgres; set both ways so a .env cannot change what is tested
os.environ["LISTINGS_ENABLED"] = "1" if _test_url else "0"
os.environ["ALERTS_ENABLED"] = "1" if _test_url else "0"
os.environ["PUBLIC_API_URL"] = "https://api.example.test"
os.environ["PUBLIC_SITE_URL"] = "https://site.example.test"
os.environ["ALERT_DAILY_LIMIT"] = "5"

_photo_dir = tempfile.TemporaryDirectory()
os.environ["PHOTO_DIR"] = _photo_dir.name

import faiss  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
import ratelimit  # noqa: E402
from database import IS_POSTGRES, SessionLocal, engine  # noqa: E402
from models import EMBEDDING_DIM, Base, Product  # noqa: E402
from search import FaissSearcher, PgvectorSearcher  # noqa: E402

postgres_only = pytest.mark.skipif(not IS_POSTGRES, reason="needs TEST_DATABASE_URL")


def pad(vector):
    """A short test vector as a 768-d one. Zeros leave inner products unchanged."""
    out = np.zeros(EMBEDDING_DIM, dtype=np.float32)
    out[:len(vector)] = vector
    return out


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    ratelimit.reset()


@pytest.fixture
def db():
    name = engine.url.database
    assert name.endswith("_test") if IS_POSTGRES else _db_dir.name in name, \
        "refusing to drop tables outside a test database"
    if IS_POSTGRES:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    #the browser test's server leaves its rows in the database it was given
    Base.metadata.drop_all(engine)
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
def backend():
    """test_search.py overrides this to run on both."""
    return "faiss"


@pytest.fixture
def use_index(client, db, backend):
    """Search these vectors, with an encoder that returns a fixed query.

    For faiss a small index is built. For pgvector the vectors are stored on the
    product rows with these ids, which must already exist.
    """
    def use(vectors, ids, query):
        vectors = np.array([pad(v) for v in vectors])
        if backend == "faiss":
            index = faiss.IndexFlatIP(EMBEDDING_DIM)
            index.add(vectors)
            searcher = FaissSearcher(index, np.array(ids))
        else:
            for pid, vector in zip(ids, vectors):
                db.get(Product, pid).embedding_siglip = vector.tobytes()
            db.commit()
            searcher = PgvectorSearcher(SessionLocal)
        query = pad(query)
        main.app.dependency_overrides[main.get_encoder] = lambda: lambda img: query
        main.app.dependency_overrides[main.get_searcher] = lambda: searcher
    return use
