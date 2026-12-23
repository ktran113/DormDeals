import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

import jobs
import photos
import worker
from conftest import pad, postgres_only
from database import SessionLocal
from models import Job, Listing, ListingImage, User

pytestmark = postgres_only

SRC = Path(__file__).parent.parent / "backend" / "src"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTO_DIR", str(tmp_path))
    return photos.get_photo_store()


@pytest.fixture
def make(db, store):
    """Listings with a cover photo and a queued job; returns their ids."""
    db.add(User(id=1, email="ada@umd.edu", password="x", name="Ada"))
    db.commit()
    buffer = BytesIO()
    Image.new("RGB", (8, 8)).save(buffer, format="JPEG")

    def make(count=1):
        ids = []
        for _ in range(count):
            listing = Listing(owner_id=1, title="Lamp", price_cents=1, condition="good",
                              area="other")
            db.add(listing)
            db.flush()
            db.add(ListingImage(listing_id=listing.id, position=0,
                                key=store.save(buffer.getvalue())))
            jobs.add_embed_job(db, listing.id)
            db.commit()
            ids.append(listing.id)
        return ids
    return make


def encode(img):
    return pad([1, 0])


def the_job(db):
    db.expire_all()
    return db.query(Job).one()


def due(db):
    """Skip the wait before the next attempt."""
    db.query(Job).update({Job.run_after: datetime.utcnow() - timedelta(seconds=1)})
    db.commit()


def expire_lease(db):
    db.query(Job).update({Job.locked_at: datetime.utcnow() - jobs.LEASE - timedelta(seconds=1)})
    db.commit()


def test_a_job_makes_the_listing_searchable(db, make, store):
    [listing_id] = make()
    changed = db.get(Listing, listing_id).updated_at
    assert jobs.run_once(encode, store) is True
    assert jobs.run_once(encode, store) is False
    assert the_job(db).status == "done"
    listing = db.get(Listing, listing_id)
    assert listing.embedding == pad([1, 0]).tobytes() and listing.updated_at == changed


def test_two_workers_never_process_one_job(db, make, store, monkeypatch):
    ids = make(8)
    taken = []
    real = jobs.claim

    def recording_claim():
        claimed = real()
        if claimed:
            taken.append(claimed[1])
        return claimed

    def slow(img):
        time.sleep(0.02)
        return pad([1, 0])

    monkeypatch.setattr(jobs, "claim", recording_claim)
    threads = [threading.Thread(target=worker.run, args=(slow, store), kwargs={"drain": True})
               for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(taken) == ids
    assert {(j.status, j.attempts) for j in db.query(Job)} == {("done", 1)}


def test_a_locked_job_is_skipped_not_waited_for(db, make):
    first, second = make(2)
    with SessionLocal() as other:
        other.query(Job).filter(Job.listing_id == first).with_for_update().one()
        claimed = []
        thread = threading.Thread(target=lambda: claimed.append(jobs.claim()), daemon=True)
        thread.start()
        thread.join(timeout=5)
        assert claimed and claimed[0][1] == second


def test_a_killed_workers_job_is_retried(db, make, store, tmp_path):
    make()
    #a real worker process, killed while it is embedding
    code = ("import sys, time, jobs, photos\n"
            "def stuck(img):\n"
            "    print('embedding', flush=True)\n"
            "    time.sleep(60)\n"
            "jobs.run_once(stuck, photos.get_photo_store())\n")
    process = subprocess.Popen([sys.executable, "-c", code], cwd=SRC, stdout=subprocess.PIPE,
                               text=True, env={**os.environ, "PHOTO_DIR": str(tmp_path)})
    try:
        assert process.stdout.readline().strip() == "embedding"
    finally:
        process.kill()
        process.wait()

    assert (the_job(db).status, the_job(db).attempts) == ("running", 1)
    assert jobs.run_once(encode, store) is False  #its lease has not run out
    expire_lease(db)
    assert jobs.run_once(encode, store) is True
    assert (the_job(db).status, the_job(db).attempts) == ("done", 2)


def test_failures_back_off_and_then_give_up(db, make, store):
    [listing_id] = make()

    def broken(img):
        raise RuntimeError("no model")

    waits = []
    for attempt in range(1, jobs.MAX_ATTEMPTS + 1):
        before = datetime.utcnow()
        assert jobs.run_once(broken, store) is True
        job = the_job(db)
        assert job.attempts == attempt
        #the type and the place are kept, the message is not: it could quote an address
        assert job.last_error.startswith("RuntimeError at ") and "no model" not in job.last_error
        waits.append((job.run_after - before) / jobs.BACKOFF)
        assert jobs.run_once(broken, store) is False  #not due yet, or given up
        if attempt < jobs.MAX_ATTEMPTS:
            assert job.status == "queued"
            due(db)
    assert job.status == "failed"
    assert [round(w) for w in waits] == [1, 2, 4, 8, 16]
    due(db)
    assert jobs.run_once(encode, store) is False
    assert jobs.failed_listings(db, [listing_id]) == {listing_id}


def test_an_abandoned_job_out_of_attempts_is_failed(db, make, store):
    make()
    jobs.claim()
    db.query(Job).update({Job.attempts: jobs.MAX_ATTEMPTS})
    expire_lease(db)
    assert jobs.run_once(encode, store) is False
    assert the_job(db).status == "failed"


def test_a_late_worker_cannot_overwrite_a_newer_claim(db, make):
    [listing_id] = make()
    old = jobs.claim()
    expire_lease(db)
    new = jobs.claim()
    assert old[2] != new[2]

    assert jobs.complete(*old, pad([0, 1]).tobytes()) is False
    jobs.fail(old[0], old[2], RuntimeError("late"))
    assert (the_job(db).status, the_job(db).claim_token) == ("running", new[2])
    assert db.get(Listing, listing_id).embedding is None
    assert jobs.complete(*new, pad([1, 0]).tobytes()) is True


def test_a_listing_deleted_during_embedding(db, make, store):
    make()

    def delete_then_encode(img):
        db.query(Listing).delete()
        db.commit()
        return pad([1, 0])

    assert jobs.run_once(delete_then_encode, store) is True
    assert db.query(Job).count() == 0 and db.query(Listing).count() == 0


def test_drain_empties_the_queue_and_returns(db, make, store):
    make(3)
    worker.run(encode, store, drain=True)
    assert [j.status for j in db.query(Job)] == ["done"] * 3


def test_a_polling_worker_survives_an_unreachable_queue(monkeypatch, store):
    calls = []

    class Stop(BaseException):
        pass

    def run_once(*args):
        calls.append(1)
        raise OSError("database away") if len(calls) == 1 else Stop

    monkeypatch.setattr(jobs, "run_once", run_once)
    with pytest.raises(Stop):
        worker.run(encode, store, poll=0)
    assert len(calls) == 2
