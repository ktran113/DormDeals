import os
import subprocess
import sys
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

import jobs
import logs
import mailer
import photos
import ratelimit
import stats
from auth import create_access_token
from conftest import pad, postgres_only
from models import (AlertDelivery, Job, Listing, SavedSearch, User, UserActivity,
                    UserVerification)

pytestmark = postgres_only


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTO_DIR", str(tmp_path))
    monkeypatch.setattr(mailer, "send_email", lambda *a, **k: None)
    logs.requests.reset()
    return photos.get_photo_store()


@pytest.fixture
def account(db):
    def make(name, verified=True):
        user = User(email=f"{name}@umd.edu", password="x", name=name)
        db.add(user)
        db.flush()
        if verified:
            db.add(UserVerification(user_id=user.id, email=f"{name}@terpmail.umd.edu"))
        db.commit()
        token = create_access_token({"sub": str(user.id)})
        return user.id, {"Authorization": f"Bearer {token}"}
    return make


def post(client, headers):
    buffer = BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, format="JPEG")
    response = client.post(
        "/listings", headers=headers, files=[("photos", ("a.jpg", buffer.getvalue()))],
        data={"title": "Lamp", "price_cents": 500, "condition": "good", "area": "other"})
    assert response.status_code == 201, response.text
    return response


def watch(db, user_id):
    db.add(SavedSearch(user_id=user_id, name="x", embedding=pad([1]).tobytes()))
    db.commit()


def work(store):
    while jobs.run_once(lambda img: pad([1]), store):
        pass


def add_job(db, listing_id, **fields):
    db.add(Job(kind=jobs.EMBED_LISTING, listing_id=listing_id, **fields))
    db.commit()


@pytest.fixture
def listing(db, account):
    owner, _ = account("owner")
    row = Listing(owner_id=owner, title="Lamp", price_cents=1, condition="good", area="other")
    db.add(row)
    db.commit()
    return row.id


def test_the_request_id_follows_the_listing_to_the_alert(client, db, account, store, caplog):
    _, seller = account("ada")
    bob, _ = account("bob")
    watch(db, bob)
    rid = post(client, seller).headers["x-request-id"]
    with caplog.at_level("INFO"):
        seen = []
        caplog.handler.addFilter(
            lambda r: seen.append((r.getMessage(), logs.request_id.get())) or True)
        work(store)
    db.expire_all()
    assert [(j.kind, j.request_id) for j in db.query(Job).order_by(Job.id)] == [
        ("embed_listing", rid), ("send_alert", rid)]
    assert seen.count(("job finished", rid)) == 2
    assert logs.request_id.get() is None


def test_a_healthy_queue(client, db, listing):
    add_job(db, listing)
    response = client.get("/health/queue")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_the_queue_check_is_limited_per_client(client, db, monkeypatch):
    monkeypatch.setattr(ratelimit, "QUEUE_CHECKS", (2, 60))
    assert [client.get("/health/queue").status_code for _ in range(3)] == [200, 200, 429]


def test_a_waiting_job_means_stuck_only_after_an_hour(client, db, listing):
    add_job(db, listing, run_after=datetime.utcnow() - timedelta(minutes=55),
            created_at=datetime.utcnow() - timedelta(days=2))
    assert client.get("/health/queue").status_code == 200
    db.query(Job).update({Job.run_after: datetime.utcnow() - timedelta(minutes=65)})
    db.commit()
    response = client.get("/health/queue")
    assert (response.status_code, response.json()) == (503, {"status": "unhealthy"})


def test_a_job_nobody_takes_back_counts_as_stuck(client, db, listing):
    add_job(db, listing, status="running",
            locked_at=datetime.utcnow() - jobs.LEASE - timedelta(minutes=65))
    figures = stats.queue()
    assert figures["past_lease"] == 1 and figures["oldest_waiting_s"] >= 65 * 60
    assert client.get("/health/queue").status_code == 503


def test_repeated_failures_in_a_day(client, db, listing):
    now = datetime.utcnow()
    for hours in (1, 2, 30, 40):
        add_job(db, listing, status="failed", failed_at=now - timedelta(hours=hours))
    assert stats.queue()["failed_24h"] == 2
    assert client.get("/health/queue").status_code == 200
    add_job(db, listing, status="failed", failed_at=now)
    assert client.get("/health/queue").status_code == 503


def test_giving_up_is_timed_and_a_retry_is_not(db, account, client, store):
    _, seller = account("ada")
    post(client, seller)

    def broken(img):
        raise RuntimeError("ada@umd.edu")

    for attempt in range(jobs.MAX_ATTEMPTS):
        db.query(Job).update({Job.run_after: datetime.utcnow() - timedelta(seconds=1)})
        db.commit()
        assert jobs.run_once(broken, store)
        db.expire_all()
        job = db.query(Job).one()
        assert (job.failed_at is None) == (attempt < jobs.MAX_ATTEMPTS - 1)
    assert stats.queue()["failed_24h"] == 1


def test_usage_leaves_out_test_accounts(client, db, account, store, monkeypatch):
    ada, ada_auth = account("ada")
    bob, bob_auth = account("bob")
    tester, tester_auth = account("tester")
    account("unverified", verified=False)
    watch(db, bob)
    watch(db, tester)
    sold = post(client, ada_auth).json()["id"]
    post(client, ada_auth)
    mine = post(client, tester_auth).json()["id"]
    work(store)
    for listing_id, headers in ((sold, ada_auth), (mine, tester_auth)):
        assert client.post(f"/listings/{listing_id}/sold", headers=headers).status_code == 200

    #either address names the account, however it is spelled
    monkeypatch.setenv("TEST_ACCOUNT_EMAILS", " Tester+x@terpmail.umd.edu ,")
    #bob has made no request of his own
    assert stats.usage() == {
        "verified_users": 2, "active_30d": 1, "listings": 2, "items_sold": 1,
        #bob about ada's two; not about the tester's, and nothing to the tester
        "alerts_sent": 2, "alerts_delivered": 0}
    monkeypatch.setenv("TEST_ACCOUNT_EMAILS", "tester@umd.edu")
    assert stats.usage()["verified_users"] == 2
    monkeypatch.delenv("TEST_ACCOUNT_EMAILS")
    assert stats.usage()["verified_users"] == 3


def test_delivery_is_recorded_as_it_was_when_sent(client, db, account, store, monkeypatch):
    _, seller = account("ada")
    bob, _ = account("bob")
    watch(db, bob)
    post(client, seller)
    work(store)
    monkeypatch.setattr(mailer, "DELIVERS", True)
    post(client, seller)
    work(store)
    db.expire_all()
    assert [d.delivered for d in db.query(AlertDelivery).order_by(AlertDelivery.id)] == [
        False, True]
    figures = stats.queue()
    assert (figures["emails_sent"], figures["emails_delivered"]) == (2, 1)
    assert stats.usage()["alerts_delivered"] == 1


def test_a_visit_is_noted_once_a_day(client, db, account):
    ada, auth = account("ada")

    def seen():
        db.expire_all()
        return db.get(UserActivity, ada).last_seen_at

    client.get("/account", headers=auth)
    first = seen()
    client.get("/account", headers=auth)
    assert seen() == first
    db.query(UserActivity).update(
        {UserActivity.last_seen_at: datetime.utcnow() - timedelta(days=31)})
    db.commit()
    assert stats.usage()["active_30d"] == 0
    client.get("/account", headers=auth)
    assert seen() > first and stats.usage()["active_30d"] == 1
    assert client.delete("/account", headers=auth).status_code == 204
    assert db.query(UserActivity).count() == 0


def test_status_is_for_admins(client, db, account, monkeypatch):
    _, auth = account("ada")
    assert client.get("/admin/status").status_code == 401
    assert client.get("/admin/status", headers=auth).status_code == 403
    monkeypatch.setenv("ADMIN_EMAILS", "ada@terpmail.umd.edu")
    body = client.get("/admin/status", headers=auth).json()
    assert set(body) == {"requests", "queue", "problems", "usage"}
    assert body["usage"]["verified_users"] == 1 and body["problems"] == []
    assert body["requests"]["requests"] == 2


def test_the_status_script_reports_from_the_database(db, listing):
    add_job(db, listing, run_after=datetime.utcnow() - timedelta(hours=2))
    out = subprocess.run(
        [sys.executable, "scripts/status.py", "--url", ""], capture_output=True, text=True,
        cwd=Path(__file__).parent.parent / "backend" / "src",
        env={**os.environ, "DATABASE_URL": os.environ["TEST_DATABASE_URL"]})
    assert out.returncode == 1, out.stderr
    assert "THE QUEUE IS STUCK" in out.stdout and "verified_users" in out.stdout
