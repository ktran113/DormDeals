"""
The row locks, tried with transactions that really overlap.

A third session holds a row the code under test needs, so the two are provably
in flight together before either can finish.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

import jobs
import mailer
import photos
from accounts import token_hash
from auth import create_access_token
from conftest import pad, postgres_only
from database import engine
from models import EmailToken, Listing, User, UserVerification

pytestmark = postgres_only


@pytest.fixture
def auth(db, monkeypatch):
    monkeypatch.setattr(mailer, "send_email", lambda *args: None)
    db.add(User(id=1, email="ada@umd.edu", password="x", name="Ada"))
    db.commit()
    return {"Authorization": f"Bearer {create_access_token({'sub': '1'})}"}


def wait_for_blocked(count):
    query = text("SELECT count(*) FROM pg_stat_activity "
                 "WHERE datname = current_database() AND wait_event_type = 'Lock'")
    for _ in range(100):
        with engine.connect() as conn:
            if conn.scalar(query) >= count:
                return
        time.sleep(0.05)
    raise AssertionError(f"fewer than {count} requests are waiting on a lock")


def both_at_once(lock, request):
    with ThreadPoolExecutor(2) as pool:
        with engine.begin() as holder:
            holder.execute(text(lock))
            futures = [pool.submit(request) for _ in range(2)]
            wait_for_blocked(2)
        return [f.result(timeout=10) for f in futures]


def test_a_code_cannot_be_used_twice_at_once(client, db, auth):
    db.add(EmailToken(user_id=1, token_hash=token_hash("code"), email="ada@umd.edu",
                      expires_at=datetime.utcnow() + timedelta(hours=1)))
    db.commit()
    responses = both_at_once(
        "SELECT * FROM email_tokens FOR UPDATE",
        lambda: client.post("/verify", headers=auth, json={"token": "code"}))
    #400, not 409: the second never gets as far as adding a verification
    assert sorted(r.status_code for r in responses) == [200, 400]
    assert db.query(UserVerification).count() == 1


def test_two_requests_at_once_leave_one_live_code(client, db, auth):
    responses = both_at_once(
        "SELECT * FROM users FOR UPDATE",
        lambda: client.post("/verify/request", headers=auth))
    assert [r.status_code for r in responses] == [200, 200]
    assert db.query(EmailToken).count() == 2
    assert db.query(EmailToken).filter(EmailToken.used_at.is_(None)).count() == 1


def add_listing(conn, key):
    """A listing with one photo, written inside the caller's transaction."""
    listing_id = conn.scalar(text(
        "INSERT INTO listings (owner_id, title, description, price_cents, condition, area, "
        "created_at, updated_at) VALUES (1, 'Lamp', '', 1, 'good', 'other', now(), now()) "
        "RETURNING id"))
    conn.execute(text("INSERT INTO listing_images (listing_id, position, key) "
                      "VALUES (:listing, 0, :key)"), {"listing": listing_id, "key": key})
    return listing_id


def test_deleting_an_account_catches_a_listing_posted_meanwhile(client, db, auth, tmp_path,
                                                                monkeypatch):
    monkeypatch.setenv("PHOTO_DIR", str(tmp_path))
    store = photos.get_photo_store()
    key = store.save(b"photo")
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as posting:  #not yet committed when the delete starts
            add_listing(posting, key)
            future = pool.submit(client.delete, "/account", headers=auth)
            wait_for_blocked(1)
        assert future.result(timeout=10).status_code == 204
    assert db.query(Listing).count() == 0
    assert not store.path(key).exists()


def test_finishing_a_job_does_not_deadlock_with_a_delete(db, auth):
    with engine.begin() as conn:
        listing_id = add_listing(conn, "k.jpg")
    jobs.add_embed_job(db, listing_id)
    db.commit()
    claimed = jobs.claim()
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as deleting:
            #what a delete does: the listing first, then the cascade to its job
            deleting.execute(text("SELECT * FROM listings FOR UPDATE"))
            future = pool.submit(jobs.complete, *claimed, pad([1, 0]).tobytes())
            wait_for_blocked(1)
            deleting.execute(text("DELETE FROM listings"))
        assert future.result(timeout=10) is False
