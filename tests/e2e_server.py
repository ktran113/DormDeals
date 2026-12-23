"""
The API as the browser test needs it: listings on, a fake encoder, the worker in
the same process, a verified user and a few catalog products.

    TEST_DATABASE_URL=postgresql://.../dormdeals_test python tests/e2e_server.py

It drops every table in that database, so the name must end in _test. No model
is downloaded and nothing under backend/data/ is read or written.
"""

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

PORT = 8001
FRONTEND_ORIGIN = "http://localhost:4173"
EMAIL, PASSWORD = "ada@umd.edu", "correct horse"  #e2e/post.spec.ts logs in with these

url = os.getenv("TEST_DATABASE_URL", "")
if not url.startswith("postgresql") or not url.split("?")[0].endswith("_test"):
    raise SystemExit("Set TEST_DATABASE_URL to a Postgres database ending in _test: "
                     "every table in it is dropped.")

photo_dir = tempfile.TemporaryDirectory()
#set before the app is imported, over anything in the shell or .env
os.environ.update(DATABASE_URL=url, PHOTO_DIR=photo_dir.name, LISTINGS_ENABLED="1",
                  ALERTS_ENABLED="1", PUBLIC_API_URL=f"http://localhost:{PORT}",
                  PUBLIC_SITE_URL=FRONTEND_ORIGIN,
                  JWT_SECRET_KEY="e2e-only-not-a-secret",
                  ALLOWED_ORIGINS=FRONTEND_ORIGIN, HF_HUB_OFFLINE="1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend" / "src"))

import numpy as np  # noqa: E402
import uvicorn  # noqa: E402
from PIL import Image  # noqa: E402
from sqlalchemy import text  # noqa: E402

import jobs  # noqa: E402
import main  # noqa: E402
import photos  # noqa: E402
from auth import hash_password  # noqa: E402
from database import SessionLocal, engine  # noqa: E402
from models import EMBEDDING_DIM, Base, Product, User, UserVerification  # noqa: E402


def encode(img):
    """A stand-in for SigLIP: the same picture gives the same unit vector."""
    pixels = np.asarray(img.convert("RGB").resize((16, 16)), dtype=np.float32).ravel()
    vector = np.zeros(EMBEDDING_DIM, dtype=np.float32)
    vector[:] = pixels[:EMBEDDING_DIM] - pixels.mean()
    return vector / (np.linalg.norm(vector) or 1)


def seed():
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        user = User(email=EMAIL, password=hash_password(PASSWORD), name="Ada")
        db.add(user)
        db.flush()
        db.add(UserVerification(user_id=user.id, email=EMAIL))
        for n, color in enumerate(("red", "green", "blue")):
            picture = Image.linear_gradient("L").rotate(90 * n).convert("RGB")
            db.add(Product(asin=f"E2E{n}", title=f"Catalog {color} item", price=10.0 + n,
                           category="Office_Products",
                           embedding_siglip=encode(picture).tobytes()))
        db.commit()


def work():
    store = photos.get_photo_store()
    while True:
        if not jobs.run_once(encode, store):
            time.sleep(0.2)


if __name__ == "__main__":
    seed()
    main.load_model = lambda: None
    main.app.dependency_overrides[main.get_encoder] = lambda: encode
    threading.Thread(target=work, daemon=True).start()
    uvicorn.run(main.app, host="127.0.0.1", port=PORT, log_level="warning")
