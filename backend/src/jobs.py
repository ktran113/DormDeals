"""
The job queue, a table in Postgres.

A job is claimed in one short transaction (SELECT ... FOR UPDATE SKIP LOCKED),
worked on with no transaction open, and finished in another. Each claim gets a
new token, and only the current token can finish the job, so a worker that was
presumed dead cannot overwrite the one that took over.
"""

import logging
import uuid
from datetime import datetime, timedelta

from PIL import Image
from sqlalchemy import and_, or_, update

import alerts
import logs
import mailer
from database import SessionLocal
from models import Job, Listing, ListingImage

EMBED_LISTING = "embed_listing"
SEND_ALERT = "send_alert"
MAX_ATTEMPTS = 5
#a job running for longer than this was left behind by a dead worker
LEASE = timedelta(minutes=5)
BACKOFF = timedelta(seconds=30)  #doubled after each failure

log = logging.getLogger("jobs")


def add_embed_job(db, listing_id):
    """Add the job to the caller's transaction."""
    db.add(Job(kind=EMBED_LISTING, listing_id=listing_id,
               request_id=logs.request_id.get()))


def failed_listings(db, listing_ids):
    rows = db.query(Job.listing_id)\
        .filter(Job.listing_id.in_(listing_ids), Job.kind == EMBED_LISTING,
                Job.status == "failed")
    return {listing_id for listing_id, in rows}


def claim():
    """Take the next due job. Returns (job id, listing id, token) or None."""
    now = datetime.utcnow()
    abandoned = and_(Job.status == "running", Job.locked_at < now - LEASE)
    with SessionLocal() as db:
        #a job that kills its worker every time must end up failed, not loop
        db.execute(update(Job)
                   .where(abandoned, Job.attempts >= MAX_ATTEMPTS)
                   .values(status="failed", claim_token=None, failed_at=now,
                           last_error="the worker stopped during the last attempt"))
        #SKIP LOCKED: two workers asking at once get different jobs, without waiting
        job = db.query(Job)\
            .filter(or_(and_(Job.status == "queued", Job.run_after <= now), abandoned))\
            .order_by(Job.run_after, Job.id)\
            .with_for_update(skip_locked=True)\
            .first()
        if job is None:
            db.commit()
            return None
        job.status = "running"
        job.attempts += 1  #counted now, so a crash counts too
        job.locked_at = now
        job.claim_token = uuid.uuid4().hex
        claimed = (job.id, job.listing_id, job.claim_token)
        db.commit()
    return claimed


def _current(job_id, token):
    return and_(Job.id == job_id, Job.status == "running", Job.claim_token == token)


def complete(job_id, listing_id, token, vector):
    """Store the vector, unless the listing is gone or the job was taken over."""
    with SessionLocal() as db:
        #listing before job, the order a delete locks them in, to avoid deadlock
        if db.query(Listing.id).filter(Listing.id == listing_id).with_for_update().first() is None:
            return False
        done = db.execute(update(Job).where(_current(job_id, token))
                          .values(status="done", claim_token=None, last_error=None))
        if not done.rowcount:
            return False
        #updated_at is when the owner last changed it, so leave it alone
        db.execute(update(Listing).where(Listing.id == listing_id)
                   .values(embedding=vector, updated_at=Listing.updated_at))
        #same transaction: a searchable listing cannot lose its alerts
        if alerts.ENABLED:
            db.add_all(Job(kind=SEND_ALERT, listing_id=listing_id, delivery_id=delivery_id,
                           request_id=logs.request_id.get())
                       for delivery_id in alerts.record_matches(db, listing_id, vector))
        db.commit()
    return True


def fail(job_id, token, error, permanent=False):
    """Queue the job again after a delay, or give up after MAX_ATTEMPTS."""
    with SessionLocal() as db:
        job = db.query(Job).filter(_current(job_id, token)).with_for_update().first()
        if job is None:
            return
        give_up = permanent or job.attempts >= MAX_ATTEMPTS
        job.status = "failed" if give_up else "queued"
        job.run_after = datetime.utcnow() + BACKOFF * 2 ** (job.attempts - 1)
        job.claim_token = None
        job.failed_at = datetime.utcnow() if give_up else None
        job.last_error = logs.describe(error)[:500]
        db.commit()


def _embed(job_id, listing_id, token, encode, store):
    with SessionLocal() as db:
        key = db.query(ListingImage.key)\
            .filter_by(listing_id=listing_id, position=0).scalar()
    if key is not None:  #None: deleted since the claim
        with Image.open(store.path(key)) as img:
            vector = encode(img.convert("RGB"))
        complete(job_id, listing_id, token, vector.tobytes())


def _send(job_id, token, delivery_id):
    alerts.send(delivery_id)
    with SessionLocal() as db:
        db.execute(update(Job).where(_current(job_id, token))
                   .values(status="done", claim_token=None, last_error=None))
        db.commit()


def run_once(encode, store):
    """Process one due job. Returns False if there was none."""
    claimed = claim()
    if claimed is None:
        return False
    job_id, listing_id, token = claimed
    context = None
    try:
        with SessionLocal() as db:
            job = db.query(Job.kind, Job.delivery_id, Job.request_id)\
                .filter(Job.id == job_id).first()
        if job is None:  #its listing was deleted since the claim
            return True
        kind, delivery_id, request_id = job
        #the lines below, and any job made here, belong to the request that posted
        context = logs.request_id.set(request_id)
        fields = {"job_id": job_id, "listing_id": listing_id, "kind": kind}
        log.info("job started", extra=fields)
        if kind == EMBED_LISTING:
            _embed(job_id, listing_id, token, encode, store)
        elif kind == SEND_ALERT:
            _send(job_id, token, delivery_id)
        else:
            fail(job_id, token, ValueError(f"unknown kind {kind}"), permanent=True)
            return True
        log.info("job finished", extra=fields)
    except mailer.PermanentEmailError as error:
        log.error("the email was refused", extra={"job_id": job_id})
        fail(job_id, token, error, permanent=True)
    except Exception as error:
        log.exception("job failed", extra={"job_id": job_id, "listing_id": listing_id})
        fail(job_id, token, error)
    finally:
        if context is not None:
            logs.request_id.reset(context)
    return True
