"""
The numbers that answer "is it healthy, and who is using it?".

Request figures are kept in this process, so they start again whenever it does,
including after the app has scaled to zero. Queue and usage figures are read
from Postgres and only exist with listings on.
"""

import math
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta

from sqlalchemy import func

import jobs
from database import SessionLocal
from models import AlertDelivery, Job, Listing, User, UserActivity, UserVerification

#how long a due job may wait, longer than a scheduled worker's interval
QUEUE_STUCK = timedelta(minutes=int(os.getenv("QUEUE_STUCK_MINUTES", "60")))
#failed jobs in 24 hours that count as repeated failure, not one bad listing
JOB_FAILURE_LIMIT = int(os.getenv("JOB_FAILURE_LIMIT", "3"))
ACTIVE_FOR = timedelta(days=30)
KEPT = 1000  #how many recent requests the percentiles are taken over


class Requests:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.started = time.monotonic()
            self.total = 0
            self.errors = 0
            self.recent = deque(maxlen=KEPT)

    def record(self, status, ms):
        with self.lock:
            self.total += 1
            self.errors += status >= 500
            self.recent.append(ms)

    def summary(self):
        with self.lock:
            times = sorted(self.recent)
            total, errors = self.total, self.errors

        def percentile(p):
            #nearest rank: a time that really was measured
            return round(times[math.ceil(p * len(times)) - 1], 1) if times else None

        return {"requests": total, "errors": errors,
                "error_rate": round(errors / total, 4) if total else 0.0,
                "p50_ms": percentile(0.5), "p95_ms": percentile(0.95),
                "uptime_s": int(time.monotonic() - self.started)}


requests = Requests()


def queue():
    """The job queue as it stands."""
    now = datetime.utcnow()
    stale = now - jobs.LEASE
    with SessionLocal() as db:
        def count(*where):
            return db.query(func.count(Job.id)).filter(*where).scalar()

        waiting_since = db.query(func.min(Job.run_after))\
            .filter(Job.status == "queued", Job.run_after <= now).scalar()
        #a job left by a dead worker has been waiting since its lease ran out
        abandoned_since = db.query(func.min(Job.locked_at))\
            .filter(Job.status == "running", Job.locked_at < stale).scalar()
        since = [t for t in (waiting_since,
                             abandoned_since and abandoned_since + jobs.LEASE) if t]
        sent = db.query(func.count(AlertDelivery.id)).filter(AlertDelivery.status == "sent")
        return {
            "queued": count(Job.status == "queued"),
            "running": count(Job.status == "running"),
            "past_lease": count(Job.status == "running", Job.locked_at < stale),
            "oldest_waiting_s": int((now - min(since)).total_seconds()) if since else 0,
            "failed": count(Job.status == "failed"),
            "failed_24h": count(Job.status == "failed",
                                Job.failed_at > now - timedelta(days=1)),
            "emails_sent": sent.scalar(),
            "emails_delivered": sent.filter(AlertDelivery.delivered).scalar(),
        }


def problems(figures):
    """What is wrong with the queue, if anything."""
    found = []
    if figures["oldest_waiting_s"] > QUEUE_STUCK.total_seconds():
        found.append("the queue is stuck")
    if figures["failed_24h"] >= JOB_FAILURE_LIMIT:
        found.append("jobs are failing repeatedly")
    return found


def _normalised(email):
    """Lowercase without any +tag, as accounts.umd_address does."""
    local, at, domain = email.strip().lower().partition("@")
    return local.split("+")[0] + at + domain


def test_accounts(db):
    """Ids of the accounts named in TEST_ACCOUNT_EMAILS, by either address."""
    named = {_normalised(e) for e in os.getenv("TEST_ACCOUNT_EMAILS", "").split(",")
             if e.strip()}
    if not named:
        return []
    rows = db.query(User.id, User.email, UserVerification.email)\
        .outerjoin(UserVerification, UserVerification.user_id == User.id)
    return [user_id for user_id, registered, proven in rows
            if _normalised(registered) in named or (proven and _normalised(proven) in named)]


def usage():
    """Counts of real people and what they did. Test accounts are left out.

    Deleted listings and accounts are gone from these counts.
    """
    now = datetime.utcnow()
    with SessionLocal() as db:
        tests = test_accounts(db)
        verified = db.query(func.count(UserVerification.user_id))\
            .filter(UserVerification.user_id.not_in(tests))
        listings = db.query(func.count(Listing.id)).filter(Listing.owner_id.not_in(tests))
        test_listings = db.query(Listing.id).filter(Listing.owner_id.in_(tests))
        #an alert about a listing since deleted has no listing left to check
        alerts = db.query(func.count(AlertDelivery.id))\
            .filter(AlertDelivery.status == "sent", AlertDelivery.user_id.not_in(tests),
                    AlertDelivery.listing_id.is_(None)
                    | AlertDelivery.listing_id.not_in(test_listings))
        return {
            "verified_users": verified.scalar(),
            "active_30d": verified.join(
                UserActivity, UserActivity.user_id == UserVerification.user_id)
                .filter(UserActivity.last_seen_at > now - ACTIVE_FOR).scalar(),
            "listings": listings.scalar(),
            "items_sold": listings.filter(Listing.status == "sold").scalar(),
            "alerts_sent": alerts.scalar(),
            "alerts_delivered": alerts.filter(AlertDelivery.delivered).scalar(),
        }
