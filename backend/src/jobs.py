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

from database import SessionLocal
from models import Job, Listing, ListingImage

EMBED_LISTING = "embed_listing"
MAX_ATTEMPTS = 5
#a job running for longer than this was left behind by a dead worker
LEASE = timedelta(minutes=5)
BACKOFF = timedelta(seconds=30)  #doubled after each failure

log = logging.getLogger("jobs")


def add_embed_job(db, listing_id):
    """Add the job to the caller's transaction."""
    db.add(Job(kind=EMBED_LISTING, listing_id=listing_id))


def failed_listings(db, listing_ids):
    rows = db.query(Job.listing_id)\
        .filter(Job.listing_id.in_(listing_ids), Job.status == "failed")
    return {listing_id for listing_id, in rows}


def claim():
    """Take the next due job. Returns (job id, listing id, token) or None."""
    now = datetime.utcnow()
    abandoned = and_(Job.status == "running", Job.locked_at < now - LEASE)
    with SessionLocal() as db:
        #a job that kills its worker every time must end up failed, not loop
        db.execute(update(Job)
                   .where(abandoned, Job.attempts >= MAX_ATTEMPTS)
                   .values(status="failed", claim_token=None,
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
        db.commit()
    return True


def fail(job_id, token, error):
    """Queue the job again after a delay, or give up after MAX_ATTEMPTS."""
    with SessionLocal() as db:
        job = db.query(Job).filter(_current(job_id, token)).with_for_update().first()
        if job is None:
            return
        job.status = "failed" if job.attempts >= MAX_ATTEMPTS else "queued"
        job.run_after = datetime.utcnow() + BACKOFF * 2 ** (job.attempts - 1)
        job.claim_token = None
        job.last_error = f"{type(error).__name__}: {error}"[:500]
        db.commit()


def run_once(encode, store):
    """Process one due job. Returns False if there was none."""
    claimed = claim()
    if claimed is None:
        return False
    job_id, listing_id, token = claimed
    try:
        with SessionLocal() as db:
            key = db.query(ListingImage.key)\
                .filter_by(listing_id=listing_id, position=0).scalar()
        if key is not None:  #None: deleted since the claim
            with Image.open(store.path(key)) as img:
                vector = encode(img.convert("RGB"))
            complete(job_id, listing_id, token, vector.tobytes())
    except Exception as error:
        log.exception("job %s for listing %s failed", job_id, listing_id)
        fail(job_id, token, error)
    return True
