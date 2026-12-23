"""
Match alerts: which saved searches a new listing matches, and sending the email.

Off unless ALERTS_ENABLED=1, which needs student listings. The API and the worker
need the same settings.
"""

import hashlib
import hmac
import os
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import Float, func, or_
from sqlalchemy.dialects.postgresql import insert

import mailer
from database import IS_POSTGRES, SessionLocal
from models import AlertDelivery, Listing, SavedSearch, User, UserVerification

#chosen by scripts/alert_threshold.py, see results/alert_threshold.md
THRESHOLD = 0.825
#emails to one person in 24 hours. An alert over this is dropped, not sent later
DAILY_LIMIT = int(os.getenv("ALERT_DAILY_LIMIT", "5"))

ENABLED = os.getenv("ALERTS_ENABLED") == "1"
#where emailed links point. Never taken from a request's Host header, which the
#sender of the request chooses
API_URL = os.getenv("PUBLIC_API_URL", "").rstrip("/")
SITE_URL = os.getenv("PUBLIC_SITE_URL", "").rstrip("/")


def check_settings():
    """Refuse to start half-configured. Called by the API and the worker."""
    if not ENABLED:
        return
    if os.getenv("LISTINGS_ENABLED") != "1" or not IS_POSTGRES:
        raise RuntimeError("ALERTS_ENABLED=1 needs LISTINGS_ENABLED=1 and a Postgres "
                           "DATABASE_URL.")
    if not API_URL or not SITE_URL:
        raise RuntimeError("ALERTS_ENABLED=1 needs PUBLIC_API_URL and PUBLIC_SITE_URL.")
    if not os.getenv("JWT_SECRET_KEY"):
        raise RuntimeError("ALERTS_ENABLED=1 needs JWT_SECRET_KEY, the same one for the "
                           "API and the worker.")


def live():
    """Whether people really get alerts, so the site may say so."""
    return ENABLED and mailer.DELIVERS


def _signature(user_id):
    #a key of its own, so that a signature is never also a login token. Changing
    #JWT_SECRET_KEY breaks the links in emails already sent
    #read here, so a worker without alerts needs no secret
    key = hmac.digest(os.environ["JWT_SECRET_KEY"].encode(), b"dormdeals unsubscribe",
                      hashlib.sha256)
    return hmac.new(key, str(user_id).encode(), hashlib.sha256).hexdigest()


def unsubscribe_token(user_id):
    return f"{user_id}.{_signature(user_id)}"


def unsubscribe_user(token):
    """The user a token was made for, or None."""
    user_id, _, signature = token.partition(".")
    if not (user_id.isascii() and user_id.isdigit() and len(user_id) < 10):
        return None
    ok = hmac.compare_digest(signature.encode(), _signature(int(user_id)).encode())
    return int(user_id) if ok else None


def record_matches(db, listing_id, vector):
    """Add, in the caller's transaction, the deliveries a listing is owed.

    One per person, for their closest matching search. Returns their ids. The
    caller holds the listing's row lock.
    """
    listing = db.query(Listing.owner_id, Listing.price_cents, Listing.status, Listing.hidden)\
        .filter(Listing.id == listing_id).one()
    if listing.status != "active" or listing.hidden:
        return []
    #<#> is the negative inner product, as in search.py
    distance = SavedSearch.embedding.op("<#>", return_type=Float)(
        np.frombuffer(vector, dtype=np.float32))
    wanted = db.query(SavedSearch.id, SavedSearch.user_id)\
        .join(UserVerification, UserVerification.user_id == SavedSearch.user_id)\
        .filter(SavedSearch.active, SavedSearch.user_id != listing.owner_id,
                or_(SavedSearch.max_price_cents.is_(None),
                    SavedSearch.max_price_cents >= listing.price_cents),
                distance <= -THRESHOLD)
    users = sorted({user_id for _, user_id in wanted})
    if not users:
        return []
    #users are locked before their searches, the order deleting an account locks
    #them in. It waits out a delete in progress and skips whoever is then gone
    users = [user_id for user_id, in db.query(User.id).filter(User.id.in_(users))
             .order_by(User.id).with_for_update(read=True, key_share=True)]
    rows = wanted.filter(SavedSearch.user_id.in_(users))\
        .order_by(distance, SavedSearch.id)\
        .with_for_update(read=True, key_share=True, of=SavedSearch).all()
    best = {}
    for search_id, user_id in rows:
        best.setdefault(user_id, search_id)
    if not best:
        return []
    #either unique constraint: this person has been matched to this listing
    added = insert(AlertDelivery).on_conflict_do_nothing().returning(AlertDelivery.id)
    return list(db.execute(added, [
        {"user_id": user_id, "saved_search_id": search_id, "listing_id": listing_id}
        for user_id, search_id in sorted(best.items())]).scalars())


def _reserve(delivery_id):
    """Recheck that the email is still wanted and take a place in the daily limit.

    Returns what to send, or None if there is nothing to send.
    """
    now = datetime.utcnow()
    with SessionLocal() as db:
        user_id = db.query(AlertDelivery.user_id).filter(AlertDelivery.id == delivery_id).scalar()
        #one reservation at a time for each person, so the limit cannot be raced
        if user_id is None or db.query(User.id).filter(User.id == user_id)\
                .with_for_update(key_share=True).first() is None:
            return None
        delivery = db.get(AlertDelivery, delivery_id, with_for_update=True)
        if delivery is None or delivery.status not in ("queued", "sending"):
            return None
        row = db.query(Listing.id, Listing.title, Listing.price_cents, UserVerification.email)\
            .select_from(SavedSearch)\
            .join(Listing, Listing.id == delivery.listing_id)\
            .join(UserVerification, UserVerification.user_id == SavedSearch.user_id)\
            .filter(SavedSearch.id == delivery.saved_search_id, SavedSearch.active,
                    Listing.status == "active", Listing.hidden.is_(False),
                    Listing.owner_id != delivery.user_id,
                    or_(SavedSearch.max_price_cents.is_(None),
                        SavedSearch.max_price_cents >= Listing.price_cents))\
            .first()
        #skipped counts too if it had a place: an attempt whose reply was lost may
        #have arrived. Never reserved means reserved_at is NULL, which never counts
        sent_today = db.query(func.count(AlertDelivery.id))\
            .filter(AlertDelivery.user_id == user_id, AlertDelivery.id != delivery_id,
                    AlertDelivery.status.in_(("sending", "sent", "skipped")),
                    AlertDelivery.reserved_at > now - timedelta(days=1)).scalar()
        if not ENABLED or row is None or sent_today >= DAILY_LIMIT:
            delivery.status = "skipped"
            db.commit()
            return None
        delivery.status = "sending"
        delivery.reserved_at = now
        db.commit()
    return user_id, row


def _set_status(delivery_id, status, **values):
    with SessionLocal() as db:
        db.query(AlertDelivery).filter(AlertDelivery.id == delivery_id)\
            .update({"status": status, **values})
        db.commit()


def message(user_id, listing_id, title, price_cents):
    """The subject, body and headers of an alert."""
    #a title is a stranger's text: no line breaks in a mail header
    title = " ".join(title.split())
    title = "".join(c for c in title if c.isprintable())
    unsubscribe = f"{API_URL}/unsubscribe?token={unsubscribe_token(user_id)}"
    body = (f"A new listing matches a photo search you saved.\n\n{title}\n"
            f"${price_cents // 100}.{price_cents % 100:02d}\n{SITE_URL}/listings/{listing_id}\n\n"
            f"Turn off all match alerts: {unsubscribe}")
    headers = {"List-Unsubscribe": f"<{unsubscribe}>",
               "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    return f"Match for your saved search: {title}", body, headers


def send(delivery_id):
    """Send one alert. Raises to have the job retried.

    A crash, or a lost reply, after the provider has the email but before it is
    recorded here sends it again on the retry.
    """
    reserved = _reserve(delivery_id)
    if reserved is None:
        return
    user_id, row = reserved
    subject, body, headers = message(user_id, row.id, row.title, row.price_cents)
    try:
        #no database connection is held while sending
        mailer.send_email(row.email, subject, body, headers=headers,
                          idempotency_key=f"alert-{delivery_id}")
    except mailer.PermanentEmailError:
        _set_status(delivery_id, "failed")
        raise
    _set_status(delivery_id, "sent", sent_at=datetime.utcnow(),
                delivered=mailer.DELIVERS)
