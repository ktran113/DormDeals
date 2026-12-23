import json
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import logs
import mailer

SRC = Path(__file__).parent.parent / "backend" / "src"


@pytest.fixture(autouse=True)
def fresh_figures():
    logs.requests.reset()


@pytest.fixture
def lines():
    """What would be written to the log, as parsed JSON."""
    written = []

    class Keep(logging.Handler):
        def emit(self, record):
            written.append(json.loads(logs._handler.format(record)))

    handler = Keep()
    logging.getLogger().addHandler(handler)
    yield written
    logging.getLogger().removeHandler(handler)


def small_app():
    app = FastAPI()

    @app.get("/items/{item}")
    def item(item: str):
        logging.getLogger("api").info("looked")
        return {}

    @app.get("/broken")
    def broken():
        raise ValueError("ada@umd.edu has token s3cret")

    app.add_middleware(logs.RequestLog)
    return app


def ours(lines):
    """Without the test client's own lines."""
    return [x for x in lines if x["logger"] == "api"]


def test_a_request_is_logged_by_template_with_its_id(lines):
    response = TestClient(small_app()).get(
        "/items/private-thing?token=s3cret", headers={"X-Request-ID": "forged"})
    rid = response.headers["x-request-id"]
    assert len(rid) == 32 and rid != "forged"
    looked, request = [x for x in lines if x["logger"] == "api"]
    #the line written inside the handler, on another thread, has the same id
    assert looked["request_id"] == request["request_id"] == rid
    assert (request["method"], request["route"], request["status"]) == ("GET", "/items/{item}", 200)
    assert "private-thing" not in json.dumps(lines) and "s3cret" not in json.dumps(lines)


def test_an_unknown_path_is_not_logged(lines):
    TestClient(small_app()).get("/reset/s3cret")
    assert ours(lines)[-1]["route"] == "other" and "s3cret" not in json.dumps(lines)


def test_an_unhandled_error_logs_where_but_not_what(lines):
    response = TestClient(small_app(), raise_server_exceptions=False).get("/broken")
    assert response.status_code == 500 and response.text == "Internal Server Error"
    assert response.headers["x-request-id"] == ours(lines)[-1]["request_id"]
    error = next(x for x in lines if x["message"] == "unhandled error")
    assert error["error"] == ["ValueError"] and any("in broken" in f for f in error["stack"])
    assert ours(lines)[-1]["status"] == 500
    assert "s3cret" not in json.dumps(lines) and "umd.edu" not in json.dumps(lines)
    assert logs.requests.summary()["errors"] == 1


def test_other_libraries_text_arguments_and_tracebacks_are_dropped(lines):
    library = logging.getLogger("some.library")
    library.warning("GET %s", "http://x/?token=s3cret")
    library.error(ValueError("s3cret"))
    library.error('Traceback (most recent call last):\n  File "a.py", line 1, in f\n'
                  "    raise ValueError('s3cret')\nsqlalchemy.exc.OperationalError: s3cret\n"
                  "DETAIL: s3cret")
    library.warning("waited %d s", 5)
    assert [x["message"] for x in lines] == [
        "GET %s", "ValueError", 'File "a.py", line 1, in f\nsqlalchemy.exc.OperationalError',
        "waited 5 s"]


def test_uvicorns_address_is_filled_in(lines):
    logging.getLogger("uvicorn.error").warning(
        "Uvicorn running on %s://%s:%d", "http", "0.0.0.0", 8000)
    assert lines[-1]["message"] == "Uvicorn running on http://0.0.0.0:8000"


def test_uvicorn_keeps_no_access_log_and_reports_through_ours():
    access = logging.getLogger("uvicorn.access")
    access.addHandler(logging.StreamHandler())
    access.disabled = False
    logging.getLogger("uvicorn").addHandler(logging.StreamHandler())
    logs.setup()
    assert access.disabled and not access.hasHandlers()
    assert logging.getLogger("uvicorn").handlers == []


def test_a_summary_is_logged_every_so_often(lines):
    app = FastAPI()
    app.add_middleware(logs.RequestLog, summary_every=0)
    TestClient(app).get("/nothing")
    summary = next(x for x in lines if x["message"] == "request summary")
    assert (summary["requests"], summary["errors"]) == (1, 0) and summary["p95_ms"] >= 0


def test_percentiles_are_times_that_were_measured():
    for ms in range(1, 101):
        logs.requests.record(500 if ms > 98 else 200, ms)
    summary = logs.requests.summary()
    assert (summary["p50_ms"], summary["p95_ms"]) == (50, 95)
    assert (summary["requests"], summary["errors"], summary["error_rate"]) == (100, 2, 0.02)


def test_mail_is_printed_only_when_asked_for(capsys, monkeypatch):
    monkeypatch.delenv("MAIL_TO_CONSOLE", raising=False)
    mailer.send_email("ada@umd.edu", "Verify", "code s3cret")
    out = capsys.readouterr()
    assert "s3cret" not in out.out + out.err and "ada@" not in out.out + out.err
    monkeypatch.setenv("MAIL_TO_CONSOLE", "1")
    mailer.send_email("ada@umd.edu", "Verify", "code s3cret")
    assert "s3cret" in capsys.readouterr().out


#the live site: SQLite and FAISS, listings off, the real startup
LIVE = """
from io import BytesIO
import faiss, numpy as np
from fastapi.testclient import TestClient
from PIL import Image
import main
from models import EMBEDDING_DIM

index = faiss.IndexFlatIP(EMBEDDING_DIM)
index.add(np.eye(1, EMBEDDING_DIM, dtype=np.float32))
main.load_model = lambda: None
main.faiss.read_index = lambda path: index
main.np.load = lambda path: np.array([1])
main.app.dependency_overrides[main.get_encoder] = lambda: lambda img: index.reconstruct(0)
photo = BytesIO()
Image.new("RGB", (8, 8)).save(photo, format="PNG")

with TestClient(main.app) as client:
    health = client.get("/health")
    assert health.json()["indexed"] == 1 and health.headers["x-request-id"]
    search = client.post("/search", files={"file": ("a.png", photo.getvalue())})
    assert search.status_code == 200, search.text
    user = {"email": "ada@umd.edu", "password": "correct horse", "name": "Ada"}
    assert client.post("/register", json=user).status_code == 200
    assert client.post("/login", json=user).status_code == 200
    assert client.get("/health/queue").status_code == 404
"""


def test_the_live_setup_still_works_and_gets_no_new_tables(tmp_path):
    path = tmp_path / "x.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{path}", "LISTINGS_ENABLED": "",
           "ALERTS_ENABLED": ""}
    out = subprocess.run([sys.executable, "-c", LIVE], cwd=SRC, env=env,
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    with sqlite3.connect(path) as con:
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert names == {"users", "products"}
    written = [json.loads(x) for x in out.stderr.splitlines() if x.startswith("{")]
    assert "/search" in [x.get("route") for x in written]
    #the shutdown summary, and nothing about who registered
    assert written[-1]["message"] == "request summary"
    assert "ada@" not in out.stdout + out.stderr


def test_the_status_script_leaves_the_sqlite_file_alone(tmp_path):
    path = tmp_path / "x.db"
    out = subprocess.run(
        [sys.executable, "scripts/status.py", "--url", ""], cwd=SRC, capture_output=True,
        text=True, env={**os.environ, "DATABASE_URL": f"sqlite:///{path}"})
    assert out.returncode == 2, out.stderr
    assert "no queue or usage counts" in out.stdout and "Nothing was checked" in out.stdout
    assert not path.exists()
