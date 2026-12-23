"""
Who is asking, and whether they have proved they own a UMD address.

Only used when listings are enabled, which needs Postgres.
"""

import hashlib
import re
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

import mailer
import photos
import ratelimit
from auth import get_current_user_id, verify_token
from database import SessionLocal
from fields import SafeStr
from models import EmailToken, Listing, ListingImage, User, UserActivity, UserVerification

UMD_DOMAINS = ("umd.edu", "terpmail.umd.edu")
TOKEN_LIFETIME = timedelta(hours=24)

router = APIRouter()


class Viewer(BaseModel):
    id: int
    email: str
    verified: bool


def umd_address(email):
    """The address in one standard form, or None if it is not a UMD one.

    Lowercase with any +tag removed, so one mailbox verifies one account.
    """
    local, _, domain = email.lower().partition("@")
    local = local.split("+")[0]
    #the whole domain must match: no subdomains, lookalikes or second @
    if domain not in UMD_DOMAINS or not re.fullmatch(r"[a-z0-9._%-]+", local):
        return None
    return f"{local}@{domain}"


def record_visit(db, user_id):
    """Note that the user was here, at most once a day, for the active-user count."""
    now = datetime.utcnow()
    row = insert(UserActivity).values(user_id=user_id, last_seen_at=now)
    try:
        db.execute(row.on_conflict_do_update(
            index_elements=[UserActivity.user_id], set_={"last_seen_at": now},
            where=UserActivity.last_seen_at < now - timedelta(days=1)))
        db.commit()
    except IntegrityError:  #the account was deleted a moment ago
        db.rollback()


def load_viewer(user_id):
    with SessionLocal() as db:
        row = db.query(User.email, UserVerification.user_id)\
            .outerjoin(UserVerification, UserVerification.user_id == User.id)\
            .filter(User.id == user_id).first()
        if row:
            record_visit(db, user_id)
    return Viewer(id=user_id, email=row[0], verified=row[1] is not None) if row else None


def current_user(user_id: int = Depends(get_current_user_id)):
    viewer = load_viewer(user_id)
    #a token outlives a deleted account
    if viewer is None:
        raise HTTPException(401, "Invalid or expired token",
                            headers={"WWW-Authenticate": "Bearer"})
    return viewer


def verified_user(viewer: Viewer = Depends(current_user)):
    if not viewer.verified:
        raise HTTPException(403, "Verify your UMD email address first.")
    return viewer


def optional_user(credentials: HTTPAuthorizationCredentials = Depends(
        HTTPBearer(auto_error=False))):
    """For public pages: the viewer, or None for anyone not logged in."""
    user_id = verify_token(credentials.credentials) if credentials else None
    return load_viewer(int(user_id)) if user_id else None


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def limit_emails(http, viewer, address):
    """Client first, then account, then inbox; a refusal uses up none of them.

    The inbox limit only counts accounts registered under another spelling of the
    address (+tag or capitals), of which anyone can make many. The one account
    registered under the address itself is exempt, so they cannot use up its
    owner's quota.
    """
    limits = [(f"mail-client:{ratelimit.client_ip(http)}", ratelimit.EMAILS_PER_CLIENT),
              (f"mail-account:{viewer.id}", ratelimit.EMAILS_PER_ACCOUNT)]
    if viewer.email != address:
        limits.append((f"mail-to:{address}", ratelimit.EMAILS_PER_ADDRESS))
    taken = []
    try:
        for key, limit in limits:
            ratelimit.take(key, limit)
            taken.append(key)
    except HTTPException:
        for key in taken:
            ratelimit.give_back(key)
        raise


class VerificationStatus(BaseModel):
    verified: bool


class Account(BaseModel):
    name: str
    email: str
    verified: bool


class ConfirmRequest(BaseModel):
    token: SafeStr


@router.get("/account", response_model=Account)
def account(viewer: Viewer = Depends(current_user)):
    """Who is logged in. The frontend uses it to notice an expired login."""
    with SessionLocal() as db:
        name = db.query(User.name).filter(User.id == viewer.id).scalar()
    return Account(name=name, email=viewer.email, verified=viewer.verified)


@router.post("/verify/request", response_model=VerificationStatus)
def request_verification(http: Request, viewer: Viewer = Depends(current_user)):
    if viewer.verified:
        return VerificationStatus(verified=True)
    address = umd_address(viewer.email)
    if address is None:
        raise HTTPException(400, "Only @umd.edu and @terpmail.umd.edu addresses can be verified.")
    limit_emails(http, viewer, address)

    token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    with SessionLocal() as db:
        #locks the user, so two requests at once cannot both leave a live token
        db.query(User.id).filter(User.id == viewer.id).with_for_update().one()
        db.execute(update(EmailToken)
                   .where(EmailToken.user_id == viewer.id, EmailToken.used_at.is_(None))
                   .values(used_at=now))
        db.add(EmailToken(user_id=viewer.id, token_hash=token_hash(token), email=address,
                          expires_at=now + TOKEN_LIFETIME))
        db.commit()

    mailer.send_email(
        address, "Verify your DormDeals account",
        "Someone registered a DormDeals account with this address. If it was not you, "
        "ignore this email.\n\nWhile logged in to that account, confirm with this code "
        f"(valid for 24 hours):\n\n{token}")
    return VerificationStatus(verified=False)


@router.post("/verify", response_model=VerificationStatus)
def confirm(request: ConfirmRequest, viewer: Viewer = Depends(current_user)):
    #needs the login as well as the code, so the owner of an address cannot
    #verify a stranger's account just by following an email
    now = datetime.utcnow()
    with SessionLocal() as db:
        #one statement, so a code cannot be used twice at the same moment
        address = db.execute(
            update(EmailToken)
            .where(EmailToken.token_hash == token_hash(request.token),
                   EmailToken.user_id == viewer.id,
                   EmailToken.used_at.is_(None),
                   EmailToken.expires_at > now)
            .values(used_at=now)
            .returning(EmailToken.email)).scalar()
        if address is None:
            raise HTTPException(400, "That code is wrong, used or expired.")
        db.add(UserVerification(user_id=viewer.id, email=address))
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, "That address already verifies another account.")
    return VerificationStatus(verified=True)


@router.delete("/account", status_code=204)
def delete_account(viewer: Viewer = Depends(current_user),
                   store=Depends(photos.get_photo_store)):
    """Removes the account, its listings and their photos. There is no undo."""
    with SessionLocal() as db:
        #locked, so no listing can be added between reading the keys and deleting
        user = db.query(User).filter(User.id == viewer.id).with_for_update().first()
        if user is None:
            return
        keys = [key for key, in db.query(ListingImage.key)
                .join(Listing, Listing.id == ListingImage.listing_id)
                .filter(Listing.owner_id == viewer.id)]
        db.delete(user)  #the database removes everything that points at it
        db.commit()
    for key in keys:
        store.delete(key)
