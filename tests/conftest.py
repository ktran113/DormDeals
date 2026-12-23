import os
import tempfile

#set before any app module is imported: the database goes to a temp file so
#tests never touch backend/data/, and auth.py refuses to import without a secret
_db_dir = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{_db_dir.name}/test.db"
os.environ["JWT_SECRET_KEY"] = "test-only-secret-not-used-anywhere-else"
os.environ["HF_HUB_OFFLINE"] = "1"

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
