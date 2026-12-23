"""
Saving a photo search, and unsubscribing from its alerts.

Only registered when alerts are enabled.
"""

from datetime import datetime
from typing import Annotated, List, Optional

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy import update

import alerts
import ratelimit
import uploads
from accounts import Viewer, current_user, verified_user
from auth import get_current_user_id
from database import SessionLocal
from embeddings_siglip import get_encoder
from fields import STORABLE
from listings import MAX_ID, LoginFirst, Price, UtcTime
from models import MAX_SEARCH_NAME, SavedSearch, User

MAX_SAVED = 5  #per account, switched off ones included

router = APIRouter()


class SaveFirst(LoginFirst):
    """Refuses a caller who may not save before the upload is read."""

    def may(self, credentials):
        viewer = verified_user(current_user(get_current_user_id(credentials)))
        ratelimit.take(f"save:{viewer.id}", ratelimit.SAVES)


upload_router = APIRouter(route_class=SaveFirst)

Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_SEARCH_NAME),
                 STORABLE]
SearchId = Annotated[int, Path(ge=1, le=MAX_ID)]


class SavedSearchOut(BaseModel):
    id: int
    name: str
    max_price_cents: Optional[int]
    active: bool
    created_at: UtcTime


class SavedSearchUpdate(BaseModel):
    active: bool


def to_out(search):
    return SavedSearchOut(**{name: getattr(search, name)
                             for name in SavedSearchOut.model_fields})


def add_search(user_id, name, max_price_cents, vector):
    with SessionLocal() as db:
        #locked, so two saves at once cannot both take the last place
        if db.query(User.id).filter(User.id == user_id)\
                .with_for_update(key_share=True).first() is None:
            raise HTTPException(401, "Invalid or expired token")
        if db.query(SavedSearch.id).filter_by(user_id=user_id).count() >= MAX_SAVED:
            raise HTTPException(
                409, f"You can save at most {MAX_SAVED} searches. Delete one first.")
        search = SavedSearch(user_id=user_id, name=name, max_price_cents=max_price_cents,
                             embedding=vector)
        db.add(search)
        db.commit()
        return to_out(search)


@upload_router.post("/saved-searches", response_model=SavedSearchOut, status_code=201)
async def create(
        file: UploadFile = File(...),
        name: Annotated[Name, Form()] = "",
        max_price_cents: Annotated[Optional[Price], Form()] = None,
        viewer: Viewer = Depends(verified_user),
        encode=Depends(get_encoder)):
    """Keeps the photo's vector, not the photo."""
    contents = await file.read(uploads.MAX_UPLOAD_BYTES + 1)
    img = await anyio.to_thread.run_sync(uploads.decode_upload, contents,
                                         limiter=uploads.decode_limiter)
    vector = await run_in_threadpool(encode, img)
    return await run_in_threadpool(
        add_search, viewer.id, name or f"Photo search of {datetime.utcnow():%Y-%m-%d}",
        max_price_cents, vector.tobytes())


@router.get("/saved-searches", response_model=List[SavedSearchOut])
def mine(viewer: Viewer = Depends(verified_user)):
    with SessionLocal() as db:
        return [to_out(search) for search in
                db.query(SavedSearch).filter_by(user_id=viewer.id).order_by(SavedSearch.id)]


def owned(db, search_id, viewer):
    search = db.get(SavedSearch, search_id)
    #someone else's looks like none at all
    if search is None or search.user_id != viewer.id:
        raise HTTPException(404, "No such saved search.")
    return search


@router.patch("/saved-searches/{search_id}", response_model=SavedSearchOut)
def switch(search_id: SearchId, changes: SavedSearchUpdate,
           viewer: Viewer = Depends(verified_user)):
    with SessionLocal() as db:
        search = owned(db, search_id, viewer)
        search.active = changes.active
        db.commit()
        return to_out(search)


@router.delete("/saved-searches/{search_id}", status_code=204)
def delete(search_id: SearchId, viewer: Viewer = Depends(verified_user)):
    with SessionLocal() as db:
        db.delete(owned(db, search_id, viewer))
        db.commit()


#no login: the signed token in the link is the proof. Opening the link changes
#nothing, because mail scanners open links; the button and mail apps send a POST

def page(body, status=200):
    return HTMLResponse(
        "<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>DormDeals alerts</title><body>{body}</body></html>",
        status_code=status, headers={"Cache-Control": "no-store",
                                     "Referrer-Policy": "no-referrer"})


def check_token(token):
    user_id = alerts.unsubscribe_user(token)
    if user_id is None:
        raise HTTPException(400, "That unsubscribe link is not valid.")
    return user_id


@router.get("/unsubscribe", response_class=HTMLResponse)
def ask(token: str):
    check_token(token)
    #no action, so the form posts to this same address, token included
    return page("<h1>Turn off match alerts?</h1>"
                "<form method=post><button>Turn off all my alerts</button></form>")


@router.post("/unsubscribe", response_class=HTMLResponse)
def unsubscribe(token: str):
    user_id = check_token(token)
    with SessionLocal() as db:
        db.execute(update(SavedSearch).where(SavedSearch.user_id == user_id)
                   .values(active=False))
        db.commit()
    return page("<h1>Alerts are off</h1>"
                "<p>Your saved searches are kept. Switch one back on from your account "
                "page.</p>")
