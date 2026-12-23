"""
Looking at reports and hiding listings.

An admin is a verified account whose proven UMD address is in ADMIN_EMAILS
(comma-separated). The address an account registered with does not count.
"""

import os

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update

import logs
import stats
from accounts import Viewer, umd_address, verified_user
from database import SessionLocal
from listings import ListingId
from models import Listing, Report, UserVerification

router = APIRouter(prefix="/admin")
MAX_REPORTS = 100


def admin_user(viewer: Viewer = Depends(verified_user)):
    admins = {umd_address(e.strip()) for e in os.getenv("ADMIN_EMAILS", "").split(",")}
    with SessionLocal() as db:
        proven = db.query(UserVerification.email)\
            .filter(UserVerification.user_id == viewer.id).scalar()
    if proven is None or proven not in admins:
        raise HTTPException(403, "Admins only.")
    return viewer


@router.get("/reports")
def reports(viewer: Viewer = Depends(admin_user)):
    """The newest reports, with what was reported."""
    with SessionLocal() as db:
        rows = db.query(Report, Listing).join(Listing, Listing.id == Report.listing_id)\
            .order_by(Report.id.desc()).limit(MAX_REPORTS).all()
        return [{"listing_id": listing.id, "title": listing.title,
                 "description": listing.description, "hidden": listing.hidden,
                 "reporter_id": report.reporter_id, "reason": report.reason}
                for report, listing in rows]


@router.get("/status")
def status(viewer: Viewer = Depends(admin_user)):
    """Health and use: this process's requests, the job queue and who is using it."""
    queue = stats.queue()
    return {"requests": logs.requests.summary(), "queue": queue,
            "problems": stats.problems(queue), "usage": stats.usage()}


def set_hidden(listing_id, hidden):
    with SessionLocal() as db:
        #hiding is not an edit by the owner, so updated_at stays
        done = db.execute(update(Listing).where(Listing.id == listing_id)
                          .values(hidden=hidden, updated_at=Listing.updated_at))
        if not done.rowcount:
            raise HTTPException(404, "No such listing.")
        db.commit()


@router.post("/listings/{listing_id}/hide", status_code=204)
def hide(listing_id: ListingId, viewer: Viewer = Depends(admin_user)):
    set_hidden(listing_id, True)


@router.post("/listings/{listing_id}/unhide", status_code=204)
def unhide(listing_id: ListingId, viewer: Viewer = Depends(admin_user)):
    set_hidden(listing_id, False)
