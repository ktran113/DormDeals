import json
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import text
from starlette.requests import Request

import alerts
import jobs
import mailer
import photos
import ratelimit
import saved_searches
from auth import create_access_token
from conftest import pad, postgres_only
from database import engine
from models import AlertDelivery, Job, Listing, SavedSearch, User, UserVerification

pytestmark = postgres_only

SRC = Path(__file__).parent.parent / "backend" / "src"


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTO_DIR", str(tmp_path))
    return photos.get_photo_store()


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def send(to, subject, body, headers=None, idempotency_key=None):
        sent.append({"to": to, "subject": subject, "body": body, "headers": headers,
                     "key": idempotency_key})
    monkeypatch.setattr(mailer, "send_email", send)
    return sent


@pytest.fixture
def account(db):
    """Make a user; returns (id, headers that log them in)."""
    def make(name, verified=True):
        user = User(email=f"{name}@umd.edu", password="x", name=name.title())
        db.add(user)
        db.flush()
        if verified:
            db.add(UserVerification(user_id=user.id, email=f"{name}.proven@umd.edu"))
        db.commit()
        token = create_access_token({"sub": str(user.id)})
        return user.id, {"Authorization": f"Bearer {token}"}
    return make


@pytest.fixture
def ada(account):
    return account("ada")


@pytest.fixture
def bob(account):
    return account("bob")


@pytest.fixture
def search(db):
    """A saved search whose vector scores `score` against a listing's."""
    def make(user_id, score=1.0, **fields):
        vector = pad([score, (1 - score ** 2) ** 0.5])
        row = SavedSearch(user_id=user_id, name="lamp", embedding=vector.tobytes(), **fields)
        db.add(row)
        db.commit()
        return row.id
    return make


def picture():
    buffer = BytesIO()
    Image.new("RGB", (32, 32), "red").save(buffer, format="PNG")
    return buffer.getvalue()


def post(client, auth, title="Desk lamp", price=1500):
    response = client.post(
        "/listings", headers=auth, files={"photos": ("a.png", picture(), "image/png")},
        data={"title": title, "price_cents": price, "condition": "good", "area": "other"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def encode(img):
    return pad([1, 0])


def work(store):
    while jobs.run_once(encode, store):
        pass


def due(db):
    """Skip the wait before the next attempt."""
    db.query(Job).update({Job.run_after: datetime.utcnow() - timedelta(seconds=1)})
    db.commit()


def statuses(db):
    db.expire_all()
    return [d.status for d in db.query(AlertDelivery).order_by(AlertDelivery.id)]


def test_a_new_listing_sends_one_email(client, db, ada, bob, search, outbox, store):
    search(bob[0])
    listing_id = post(client, ada[1])
    work(store)
    [mail] = outbox
    #the proven address, not the one the account registered with
    assert mail["to"] == "bob.proven@umd.edu"
    assert f"https://site.example.test/listings/{listing_id}" in mail["body"]
    assert "ada" not in (mail["subject"] + mail["body"]).lower()
    delivery = db.query(AlertDelivery).one()
    assert (delivery.status, mail["key"]) == ("sent", f"alert-{delivery.id}")
    assert delivery.sent_at is not None


def test_rerunning_a_job_sends_nothing_twice(client, db, ada, bob, search, outbox, store):
    search(bob[0])
    post(client, ada[1])
    work(store)
    #both jobs again, as after a worker died just before marking them done
    db.query(Job).update({Job.status: "queued", Job.attempts: 0})
    db.commit()
    due(db)
    work(store)
    assert len(outbox) == 1 and statuses(db) == ["sent"]
    assert db.query(Job).filter(Job.kind == jobs.SEND_ALERT).count() == 1


def test_a_temporary_email_failure_retries(client, db, ada, bob, search, monkeypatch,
                                           outbox, store):
    search(bob[0])
    post(client, ada[1])
    deliver = mailer.send_email
    failures = [TimeoutError("slow"), TimeoutError("slow")]

    def flaky(*args, **kwargs):
        if failures:
            raise failures.pop()
        deliver(*args, **kwargs)

    monkeypatch.setattr(mailer, "send_email", flaky)
    work(store)
    for _ in range(2):
        assert not outbox
        due(db)
        work(store)
    assert len(outbox) == 1 and statuses(db) == ["sent"]
    assert db.query(Job).filter(Job.kind == jobs.SEND_ALERT).one().attempts == 3


def test_a_permanent_email_failure_stops(client, db, ada, bob, search, monkeypatch, store):
    search(bob[0])
    post(client, ada[1])
    calls = []

    def refuse(*args, **kwargs):
        calls.append(1)
        raise mailer.PermanentEmailError("no such mailbox")

    monkeypatch.setattr(mailer, "send_email", refuse)
    work(store)
    due(db)
    work(store)
    job = db.query(Job).filter(Job.kind == jobs.SEND_ALERT).one()
    assert (len(calls), job.status, statuses(db)) == (1, "failed", ["failed"])
    #a failed email does not make the listing look unprocessed to its owner
    assert jobs.failed_listings(db, [job.listing_id]) == set()


def test_unsubscribed_users_get_nothing(client, db, ada, bob, search, outbox, store):
    search(bob[0])
    search(bob[0])
    post(client, ada[1])
    jobs.run_once(encode, store)  #matched, the email still queued
    token = alerts.unsubscribe_token(bob[0])

    #opening the link changes nothing
    assert "<form method=post>" in client.get(f"/unsubscribe?token={token}").text
    assert db.query(SavedSearch).filter(SavedSearch.active).count() == 2
    #what a mail app sends for List-Unsubscribe-Post, with no login
    assert client.post(f"/unsubscribe?token={token}",
                       data={"List-Unsubscribe": "One-Click"}).status_code == 200
    db.expire_all()
    assert db.query(SavedSearch).filter(SavedSearch.active).count() == 0

    post(client, ada[1])
    work(store)
    assert outbox == [] and statuses(db) == ["skipped"]


@pytest.mark.parametrize("token", ["", "1", "1.abc", "x.y", "9999999999.a", "²." + "0" * 64,
                                   "1.é"])
def test_bad_unsubscribe_tokens(client, db, ada, search, token):
    search(ada[0])
    assert client.post("/unsubscribe", params={"token": token}).status_code == 400
    assert db.query(SavedSearch).one().active


def test_a_token_only_unsubscribes_its_own_user(client, db, ada, bob, search):
    search(ada[0])
    search(bob[0])
    forged = f"{bob[0]}.{alerts.unsubscribe_token(ada[0]).split('.')[1]}"
    assert client.post("/unsubscribe", params={"token": forged}).status_code == 400
    client.post("/unsubscribe", params={"token": alerts.unsubscribe_token(ada[0])})
    db.expire_all()
    assert [s.active for s in db.query(SavedSearch).order_by(SavedSearch.id)] == [False, True]


def test_the_email_has_one_click_unsubscribe_headers(client, ada, bob, search, outbox, store):
    search(bob[0])
    post(client, ada[1], title="Lamp\r\nBcc: x@example.com")
    work(store)
    [mail] = outbox
    assert "\n" not in mail["subject"] and "\r" not in mail["subject"]
    url = re.fullmatch(r"<(https://api\.example\.test/unsubscribe\?token=.+)>",
                       mail["headers"]["List-Unsubscribe"]).group(1)
    assert url in mail["body"]
    assert mail["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert client.post(url.replace("https://api.example.test", "")).status_code == 200


@pytest.mark.parametrize("fields, score, matches", [
    ({}, alerts.THRESHOLD + 0.001, True),
    ({}, alerts.THRESHOLD - 0.001, False),
    ({"max_price_cents": 1500}, 1.0, True),
    ({"max_price_cents": 1499}, 1.0, False),
    ({"active": False}, 1.0, False),
])
def test_what_matches(client, db, ada, bob, search, outbox, store, fields, score, matches):
    search(bob[0], score, **fields)
    post(client, ada[1])
    work(store)
    assert len(outbox) == db.query(AlertDelivery).count() == int(matches)


def test_no_alert_for_your_own_listing_or_without_verification(client, db, ada, account,
                                                              search, outbox, store):
    search(ada[0])
    search(account("eve", verified=False)[0])
    post(client, ada[1])
    work(store)
    assert outbox == [] and db.query(AlertDelivery).count() == 0


def test_two_matching_searches_send_one_email(client, db, ada, bob, search, outbox, store):
    search(bob[0], 0.9)
    closest = search(bob[0], 1.0)
    post(client, ada[1])
    work(store)
    assert len(outbox) == 1
    assert db.query(AlertDelivery).one().saved_search_id == closest


@pytest.mark.parametrize("change", ["sold", "hidden", "price", "search off", "search deleted",
                                    "unverified"])
def test_rechecked_before_sending(client, db, ada, bob, search, outbox, store, change):
    search_id = search(bob[0], max_price_cents=2000)
    post(client, ada[1])
    jobs.run_once(encode, store)
    if change == "sold":
        db.query(Listing).update({Listing.status: "sold"})
    elif change == "hidden":
        db.query(Listing).update({Listing.hidden: True})
    elif change == "price":
        db.query(Listing).update({Listing.price_cents: 2001})
    elif change == "search off":
        db.query(SavedSearch).update({SavedSearch.active: False})
    elif change == "search deleted":
        db.query(SavedSearch).filter(SavedSearch.id == search_id).delete()
    else:
        db.query(UserVerification).filter(UserVerification.user_id == bob[0]).delete()
    db.commit()
    work(store)
    assert outbox == [] and statuses(db) == ["skipped"]


def test_the_daily_limit(client, db, ada, bob, search, outbox, store):
    search(bob[0])
    for _ in range(alerts.DAILY_LIMIT + 1):
        post(client, ada[1])
        work(store)
    assert len(outbox) == alerts.DAILY_LIMIT and statuses(db)[-1] == "skipped"

    #deleting listings and searches does not give the places back
    db.query(Listing).delete()
    db.query(SavedSearch).delete()
    db.commit()
    search(bob[0])
    post(client, ada[1])
    work(store)
    assert len(outbox) == alerts.DAILY_LIMIT

    db.query(AlertDelivery).update(
        {AlertDelivery.reserved_at: datetime.utcnow() - timedelta(days=1, seconds=1)})
    db.commit()
    post(client, ada[1])
    work(store)
    assert len(outbox) == alerts.DAILY_LIMIT + 1


def test_two_workers_cannot_exceed_the_daily_limit(client, db, ada, bob, search, monkeypatch,
                                                  outbox, store):
    monkeypatch.setattr(alerts, "DAILY_LIMIT", 1)
    search(bob[0])
    for _ in range(4):
        post(client, ada[1])
    for _ in range(4):
        jobs.run_once(encode, store)  #the four embeddings, leaving four emails
    threads = [threading.Thread(target=work, args=(store,)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert len(outbox) == 1
    assert sorted(statuses(db)) == ["sent", "skipped", "skipped", "skipped"]


def wait_for_blocked(count):
    for _ in range(200):
        with engine.connect() as conn:
            if conn.execute(text("SELECT count(*) FROM pg_stat_activity "
                                 "WHERE wait_event_type = 'Lock'")).scalar() >= count:
                return
        threading.Event().wait(0.05)
    raise AssertionError("nothing is waiting on a lock")


def test_recipient_deleted_during_matching(client, db, ada, bob, search, store):
    search(bob[0])
    post(client, ada[1])
    claimed = jobs.claim()
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as deleting:
            deleting.execute(text("DELETE FROM users WHERE id = :id"), {"id": bob[0]})
            future = pool.submit(jobs.complete, *claimed, pad([1, 0]).tobytes())
            wait_for_blocked(1)
        assert future.result(timeout=10) is True
    assert db.query(AlertDelivery).count() == 0
    assert db.query(Listing).one().embedding is not None


def test_listing_deleted_before_its_email(client, db, ada, bob, search, outbox, store):
    search(bob[0])
    listing_id = post(client, ada[1])
    jobs.run_once(encode, store)
    assert client.delete(f"/listings/{listing_id}", headers=ada[1]).status_code == 204
    work(store)
    assert outbox == [] and db.query(Job).count() == 0


def test_no_matching_while_alerts_are_off(client, db, ada, bob, search, monkeypatch, store):
    monkeypatch.setattr(alerts, "ENABLED", False)
    search(bob[0])
    post(client, ada[1])
    work(store)
    assert db.query(AlertDelivery).count() == 0


def save(client, auth, contents=None, **data):
    return client.post("/saved-searches", headers=auth, data=data,
                       files={"file": ("a.png", contents or picture(), "image/png")})


@pytest.fixture
def fake_encoder():
    import main
    main.app.dependency_overrides[main.get_encoder] = lambda: encode


def test_saving_a_search(client, db, ada, bob, fake_encoder):
    body = save(client, ada[1], name="  Lamp ", max_price_cents=2000).json()
    assert (body["name"], body["max_price_cents"], body["active"]) == ("Lamp", 2000, True)
    assert db.query(SavedSearch).one().embedding == pad([1, 0]).tobytes()
    assert save(client, ada[1]).json()["name"].startswith("Photo search of ")

    assert [s["id"] for s in client.get("/saved-searches", headers=ada[1]).json()][0] == body["id"]
    assert client.get("/saved-searches", headers=bob[1]).json() == []
    url = f"/saved-searches/{body['id']}"
    assert client.patch(url, headers=bob[1], json={"active": False}).status_code == 404
    assert client.delete(url, headers=bob[1]).status_code == 404
    assert client.patch(url, headers=ada[1], json={"active": False}).json()["active"] is False
    assert client.delete(url, headers=ada[1]).status_code == 204
    assert db.query(SavedSearch).count() == 1


def test_saving_needs_a_verified_login(client, account, fake_encoder):
    assert save(client, {}).status_code in (401, 403)
    assert save(client, account("eve", verified=False)[1]).status_code == 403
    #refused before the upload is looked at
    assert save(client, {"Authorization": "Bearer junk"}, contents=b"junk").status_code == 401


def test_saving_rejects_bad_input(client, ada, fake_encoder):
    assert save(client, ada[1], contents=b"junk").status_code == 400
    assert save(client, ada[1], max_price_cents=-1).status_code == 422
    assert save(client, ada[1], name="x" * 101).status_code == 422


def test_the_saved_search_limit_holds_for_saves_at_once(db, ada):
    #not through the client: each of its threads has an event loop of its own,
    #which the shared decode limiter cannot work across
    def add(_):
        try:
            saved_searches.add_search(ada[0], "lamp", None, pad([1, 0]).tobytes())
            return 201
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(8) as pool:
        assert sorted(pool.map(add, range(8))) == [201] * 5 + [409] * 3


@pytest.mark.parametrize("env, message", [
    ({"LISTINGS_ENABLED": "0"}, "needs LISTINGS_ENABLED=1"),
    ({"PUBLIC_API_URL": ""}, "needs PUBLIC_API_URL"),
])
def test_refuses_to_start_half_configured(env, message):
    result = subprocess.run(
        [sys.executable, "-c", "import main"], cwd=SRC, capture_output=True, text=True,
        env={**os.environ, "ALERTS_ENABLED": "1", **env})
    assert result.returncode != 0 and message in result.stderr


def test_live_only_when_email_is_really_delivered(client, monkeypatch):
    health = client.get("/health").json()
    assert (health["alerts"], health["alerts_live"]) == (True, False)
    monkeypatch.setattr(mailer, "DELIVERS", True)
    assert client.get("/health").json()["alerts_live"] is True


def test_the_threshold_is_the_measured_one():
    results = SRC.parent.parent / "results" / "alert_threshold.json"
    assert alerts.THRESHOLD == json.loads(results.read_text())["threshold"]


def test_owner_account_deleted_during_matching(client, db, ada, bob, search, store):
    search(bob[0])
    post(client, ada[1])
    claimed = jobs.claim()
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as deleting:
            #as delete_account does: the user's row, then everything by cascade
            deleting.execute(text("DELETE FROM users WHERE id = :id"), {"id": ada[0]})
            future = pool.submit(jobs.complete, *claimed, pad([1, 0]).tobytes())
            wait_for_blocked(1)
        assert future.result(timeout=10) is False
    assert db.query(AlertDelivery).count() == 0 and db.query(Job).count() == 0


#each of these deletes an account that holds its user row but has not yet
#cascaded. Without the user lock, the other side deadlocks or does not wait
def test_lock_then_delete_during_matching(client, db, ada, bob, search, store):
    search(bob[0])
    post(client, ada[1])
    claimed = jobs.claim()
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as deleting:
            deleting.execute(text("SELECT id FROM users WHERE id = :id FOR UPDATE"),
                             {"id": bob[0]})
            future = pool.submit(jobs.complete, *claimed, pad([1, 0]).tobytes())
            wait_for_blocked(1)
            deleting.execute(text("DELETE FROM users WHERE id = :id"), {"id": bob[0]})
        assert future.result(timeout=10) is True
    assert db.query(AlertDelivery).count() == 0


def test_lock_then_delete_before_sending(client, db, ada, bob, search, outbox, store):
    search(bob[0])
    post(client, ada[1])
    jobs.run_once(encode, store)
    delivery_id = db.query(AlertDelivery.id).scalar()
    db.commit()
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as deleting:
            deleting.execute(text("SELECT id FROM users WHERE id = :id FOR UPDATE"),
                             {"id": bob[0]})
            future = pool.submit(alerts.send, delivery_id)
            wait_for_blocked(1)
            deleting.execute(text("DELETE FROM users WHERE id = :id"), {"id": bob[0]})
        future.result(timeout=10)
    assert outbox == []


def test_a_send_waits_for_another_reservation(client, db, ada, bob, search, monkeypatch,
                                              outbox, store):
    monkeypatch.setattr(alerts, "DAILY_LIMIT", 1)
    search(bob[0])
    for _ in range(2):
        post(client, ada[1])
    for _ in range(2):
        jobs.run_once(encode, store)  #the embeddings, queued before either email
    first, second = [i for i, in db.query(AlertDelivery.id).order_by(AlertDelivery.id)]
    db.commit()
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as other:  #another worker, halfway through reserving
            other.execute(text("SELECT id FROM users WHERE id = :id FOR NO KEY UPDATE"),
                          {"id": bob[0]})
            other.execute(text("UPDATE alert_deliveries SET status = 'sending', "
                               "reserved_at = :now WHERE id = :id"),
                          {"now": datetime.utcnow(), "id": first})
            future = pool.submit(alerts.send, second)
            wait_for_blocked(1)
        future.result(timeout=10)
    assert outbox == [] and statuses(db) == ["sending", "skipped"]


def test_an_email_being_retried_keeps_its_place(client, db, ada, bob, search, monkeypatch,
                                                store):
    monkeypatch.setattr(alerts, "DAILY_LIMIT", 1)
    accepted = []

    def lost_reply(to, subject, body, **kwargs):
        accepted.append(subject)
        raise TimeoutError("reply lost")

    monkeypatch.setattr(mailer, "send_email", lost_reply)
    search(bob[0])
    first = post(client, ada[1])
    work(store)
    post(client, ada[1])
    work(store)  #while the first is still waiting to be retried
    assert (len(accepted), statuses(db)) == (1, ["sending", "skipped"])

    #the first is then dropped: it may have arrived, so its place stays taken
    db.query(Listing).filter(Listing.id == first).update({Listing.status: "sold"})
    db.commit()
    due(db)
    work(store)
    post(client, ada[1])
    work(store)
    assert (len(accepted), statuses(db)) == (1, ["skipped"] * 3)


def test_alerts_switched_off_drop_queued_emails(client, db, ada, bob, search, monkeypatch,
                                                outbox, store):
    search(bob[0])
    post(client, ada[1])
    jobs.run_once(encode, store)
    monkeypatch.setattr(alerts, "ENABLED", False)
    work(store)
    assert outbox == [] and statuses(db) == ["skipped"]


def test_saving_is_rate_limited(client, ada, bob, fake_encoder, monkeypatch):
    monkeypatch.setattr(ratelimit, "SAVES", (2, 3600))
    assert [save(client, ada[1]).status_code for _ in range(3)] == [201, 201, 429]
    assert save(client, bob[1]).status_code == 201  #per account


@pytest.mark.parametrize("who, status", [(None, 401), ("eve", 403)])
def test_the_upload_is_not_read_until_the_caller_may_save(client, account, monkeypatch,
                                                         who, status):
    def read(*args, **kwargs):
        raise AssertionError("the upload was read")

    headers = account(who, verified=False)[1] if who else {}
    monkeypatch.setattr(Request, "form", read)
    assert save(client, headers).status_code == status


def import_worker(**env):
    #an empty value, not a missing one, so that a .env file cannot fill it in
    return subprocess.run(
        [sys.executable, "-c", "import worker; worker.alerts.check_settings()"], cwd=SRC,
        capture_output=True, text=True, env={**os.environ, "JWT_SECRET_KEY": "", **env})


def test_the_worker_needs_the_secret_only_with_alerts_on():
    off = import_worker(ALERTS_ENABLED="0")
    assert off.returncode == 0, off.stderr
    on = import_worker(ALERTS_ENABLED="1")
    assert on.returncode != 0 and "needs JWT_SECRET_KEY" in on.stderr
