"""
Student listings: create, read, update, mark sold, delete and browse.

Only registered when listings are enabled. A hidden listing and its photos
look like they do not exist to everyone but the owner.
"""

import base64
from datetime import datetime, timezone
from typing import Annotated, List, Literal, Optional

import anyio
from fastapi import (APIRouter, Depends, File, Form, HTTPException, Path, Query, Request,
                     UploadFile)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer
from pydantic import (AfterValidator, BaseModel, ConfigDict, Field, StringConstraints,
                      model_validator)
from sqlalchemy import Float, tuple_
from sqlalchemy.exc import IntegrityError

import jobs
import photos
import ratelimit
import uploads
from accounts import Viewer, current_user, optional_user, verified_user
from auth import get_current_user_id
from database import SessionLocal
from fields import STORABLE
from models import (AREAS, CONDITIONS, MAX_DESCRIPTION, MAX_PHOTOS, MAX_PRICE_CENTS,
                    MAX_REASON, MAX_TITLE, Listing, ListingImage, Report, User,
                    UserVerification)

router = APIRouter()


class LoginFirst(APIRoute):
    """Refuses a caller who may not post before the upload is read.

    FastAPI reads the whole body before it runs any dependency.
    """

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def check_first(request: Request):
            credentials = await HTTPBearer()(request)
            await run_in_threadpool(self.may, credentials)
            return await handler(request)
        return check_first

    def may(self, credentials):
        may_post(credentials)


def may_post(credentials):
    viewer = verified_user(current_user(get_current_user_id(credentials)))
    ratelimit.take(f"post:{viewer.id}", ratelimit.POSTS)


upload_router = APIRouter(route_class=LoginFirst)

PAGE_SIZE = 20
MAX_PAGE_SIZE = 50
MAX_ID = 2**31 - 1

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                         max_length=MAX_TITLE), STORABLE]
Description = Annotated[str, StringConstraints(strip_whitespace=True,
                                              max_length=MAX_DESCRIPTION), STORABLE]
Price = Annotated[int, Field(ge=0, le=MAX_PRICE_CENTS)]
Condition = Literal[CONDITIONS]
Area = Literal[AREAS]
ListingId = Annotated[int, Path(ge=1, le=MAX_ID)]
#the columns hold UTC without a zone; say so, or browsers read them as local time
UtcTime = Annotated[datetime, AfterValidator(lambda t: t.replace(tzinfo=timezone.utc))]


class Contact(BaseModel):
    name: str
    email: str


class ListingOut(BaseModel):
    id: int
    title: str
    description: str
    price_cents: int
    condition: str
    area: str
    status: str
    hidden: bool
    created_at: UtcTime
    updated_at: UtcTime
    photos: List[str]
    is_owner: bool
    contact: Optional[Contact] = None
    #for the owner only: processing, searchable or failed
    search_state: Optional[str] = None


class ListingPage(BaseModel):
    items: List[ListingOut]
    next_cursor: Optional[str]


class ListingResult(BaseModel):
    """A student listing in search results. No owner or contact details."""
    id: int
    title: str
    price_cents: int
    condition: str
    area: str
    photo: str
    score: float


class ReportRequest(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                             max_length=MAX_REASON), STORABLE]


class ListingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[Title] = None
    description: Optional[Description] = None
    price_cents: Optional[Price] = None
    condition: Optional[Condition] = None
    area: Optional[Area] = None

    @model_validator(mode="after")
    def no_nulls(self):
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("fields cannot be null")
        return self


def search_listings(vector, k):
    """The k listings for sale whose cover photo is nearest to the vector."""
    #<#> is the negative inner product, as in search.py
    distance = Listing.embedding.op("<#>", return_type=Float)(vector)
    with SessionLocal() as db:
        rows = db.query(Listing, distance)\
            .filter(Listing.status == "active", Listing.hidden.is_(False),
                    Listing.embedding.is_not(None))\
            .order_by(distance, Listing.id)\
            .limit(k).all()
        return [ListingResult(
            id=x.id, title=x.title, price_cents=x.price_cents, condition=x.condition,
            area=x.area, photo=f"/listings/{x.id}/photos/0", score=-float(d))
            for x, d in rows]


def to_out(db, listings, viewer):
    ids = [listing.id for listing in listings]
    urls = {i: [] for i in ids}
    images = db.query(ListingImage.listing_id, ListingImage.position)\
        .filter(ListingImage.listing_id.in_(ids)).order_by(ListingImage.position)
    for listing_id, position in images:
        urls[listing_id].append(f"/listings/{listing_id}/photos/{position}")
    own = [x.id for x in listings if viewer and viewer.id == x.owner_id]
    failed = jobs.failed_listings(db, own)

    def state(listing):
        if listing.id not in own:
            return None
        if listing.id in failed:
            return "failed"
        return "processing" if listing.embedding is None else "searchable"

    return [ListingOut(
        **{name: getattr(listing, name) for name in (
            "id", "title", "description", "price_cents", "condition", "area", "status",
            "hidden", "created_at", "updated_at")},
        photos=urls[listing.id],
        is_owner=listing.id in own,
        search_state=state(listing),
    ) for listing in listings]


def visible(db, listing_id, viewer):
    listing = db.get(Listing, listing_id)
    if listing is None or (listing.hidden and (viewer is None or viewer.id != listing.owner_id)):
        raise HTTPException(404, "No such listing.")
    return listing


def owned(db, listing_id, viewer):
    listing = visible(db, listing_id, viewer)
    if listing.owner_id != viewer.id:
        raise HTTPException(403, "Only the owner can change a listing.")
    return listing


def save_listing(store, viewer, fields, pictures):
    keys = []
    try:
        for picture in pictures:
            keys.append(store.save(picture))
        with SessionLocal() as db:
            listing = Listing(owner_id=viewer.id, **fields)
            db.add(listing)
            db.flush()
            db.add_all(ListingImage(listing_id=listing.id, position=n, key=key)
                       for n, key in enumerate(keys))
            #same transaction: a listing can never exist without its job
            jobs.add_embed_job(db, listing.id)
            db.commit()
            listing_id = listing.id
    except Exception:
        for key in keys:
            store.delete(key)
        raise
    #the listing is committed now, so its files must stay whatever happens next
    with SessionLocal() as db:
        return to_out(db, [db.get(Listing, listing_id)], viewer)[0]


@upload_router.post("/listings", response_model=ListingOut, status_code=201)
async def create(
        title: Annotated[Title, Form()],
        price_cents: Annotated[Price, Form()],
        condition: Annotated[Condition, Form()],
        area: Annotated[Area, Form()],
        files: Annotated[List[UploadFile], File(alias="photos")],
        description: Annotated[Description, Form()] = "",
        viewer: Viewer = Depends(verified_user),
        store=Depends(photos.get_photo_store)):
    if len(files) > MAX_PHOTOS:
        raise HTTPException(400, f"A listing can have at most {MAX_PHOTOS} photos.")
    #every photo is checked before anything is stored
    pictures = []
    for file in files:
        contents = await file.read(uploads.MAX_UPLOAD_BYTES + 1)
        pictures.append(await anyio.to_thread.run_sync(
            photos.prepare_photo, contents, limiter=uploads.decode_limiter))
    fields = dict(title=title, description=description, price_cents=price_cents,
                  condition=condition, area=area)
    return await run_in_threadpool(save_listing, store, viewer, fields, pictures)


def encode_cursor(listing):
    text = f"{listing.created_at.isoformat()}|{listing.id}"
    return base64.urlsafe_b64encode(text.encode()).decode()


def decode_cursor(cursor):
    try:
        created_at, listing_id = base64.urlsafe_b64decode(cursor).decode().split("|")
        created_at, listing_id = datetime.fromisoformat(created_at), int(listing_id)
        if created_at.tzinfo or not 1 <= listing_id <= MAX_ID:
            raise ValueError
    except ValueError:
        raise HTTPException(400, "Bad cursor.")
    return created_at, listing_id


@router.get("/listings", response_model=ListingPage)
def browse(
        area: Optional[Area] = None,
        condition: Optional[Condition] = None,
        min_price_cents: Annotated[Optional[int], Query(ge=0, le=MAX_PRICE_CENTS)] = None,
        max_price_cents: Annotated[Optional[int], Query(ge=0, le=MAX_PRICE_CENTS)] = None,
        mine: bool = False,
        cursor: Optional[str] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = PAGE_SIZE,
        viewer: Optional[Viewer] = Depends(optional_user)):
    """Newest first. Only active listings, except your own with mine=true."""
    if mine and viewer is None:
        raise HTTPException(401, "Log in to see your listings.")
    with SessionLocal() as db:
        query = db.query(Listing)
        if mine:
            query = query.filter(Listing.owner_id == viewer.id)
        else:
            query = query.filter(Listing.status == "active", Listing.hidden.is_(False))
        if area:
            query = query.filter(Listing.area == area)
        if condition:
            query = query.filter(Listing.condition == condition)
        if min_price_cents is not None:
            query = query.filter(Listing.price_cents >= min_price_cents)
        if max_price_cents is not None:
            query = query.filter(Listing.price_cents <= max_price_cents)
        if cursor:
            #strictly after the last listing seen, so new posts do not shift pages
            query = query.filter(
                tuple_(Listing.created_at, Listing.id) < decode_cursor(cursor))
        rows = query.order_by(Listing.created_at.desc(), Listing.id.desc())\
            .limit(limit + 1).all()
        next_cursor = encode_cursor(rows[limit - 1]) if len(rows) > limit else None
        return ListingPage(items=to_out(db, rows[:limit], viewer), next_cursor=next_cursor)


@router.get("/listings/{listing_id}", response_model=ListingOut)
def read(listing_id: ListingId, viewer: Optional[Viewer] = Depends(optional_user)):
    with SessionLocal() as db:
        listing = visible(db, listing_id, viewer)
        out = to_out(db, [listing], viewer)[0]
        #contact details are only for people who have proved they are at UMD
        if viewer and viewer.verified:
            name, email = db.query(User.name, UserVerification.email)\
                .join(UserVerification, UserVerification.user_id == User.id)\
                .filter(User.id == listing.owner_id).one()
            out.contact = Contact(name=name, email=email)
        return out


@router.get("/listings/{listing_id}/photos/{position}")
def photo(listing_id: ListingId,
          position: Annotated[int, Path(ge=0, lt=MAX_PHOTOS)],
          viewer: Optional[Viewer] = Depends(optional_user),
          store=Depends(photos.get_photo_store)):
    with SessionLocal() as db:
        visible(db, listing_id, viewer)
        key = db.query(ListingImage.key)\
            .filter_by(listing_id=listing_id, position=position).scalar()
    if key is None or not store.path(key).is_file():
        raise HTTPException(404, "No such photo.")
    return FileResponse(store.path(key), media_type="image/jpeg")


@router.patch("/listings/{listing_id}", response_model=ListingOut)
def update(listing_id: ListingId, changes: ListingUpdate,
           viewer: Viewer = Depends(verified_user)):
    with SessionLocal() as db:
        listing = owned(db, listing_id, viewer)
        for name, value in changes.model_dump(exclude_unset=True).items():
            setattr(listing, name, value)
        db.commit()
        return to_out(db, [listing], viewer)[0]


@router.post("/listings/{listing_id}/sold", response_model=ListingOut)
def mark_sold(listing_id: ListingId, viewer: Viewer = Depends(verified_user)):
    with SessionLocal() as db:
        listing = owned(db, listing_id, viewer)
        listing.status = "sold"
        db.commit()
        return to_out(db, [listing], viewer)[0]


@router.post("/listings/{listing_id}/report", status_code=204)
def report(listing_id: ListingId, request: ReportRequest,
           viewer: Viewer = Depends(verified_user)):
    with SessionLocal() as db:
        if visible(db, listing_id, viewer).owner_id == viewer.id:
            raise HTTPException(400, "You cannot report your own listing.")
        db.add(Report(listing_id=listing_id, reporter_id=viewer.id, reason=request.reason))
        try:
            db.commit()
        except IntegrityError:  #the unique pair
            raise HTTPException(409, "You have already reported this listing.")


@router.delete("/listings/{listing_id}", status_code=204)
def delete(listing_id: ListingId, viewer: Viewer = Depends(verified_user),
           store=Depends(photos.get_photo_store)):
    with SessionLocal() as db:
        listing = owned(db, listing_id, viewer)
        keys = [k for k, in db.query(ListingImage.key).filter_by(listing_id=listing_id)]
        db.delete(listing)  #the database removes its images, jobs and reports
        db.commit()
    #after the commit: a crash here leaves an unused file, never a broken listing
    for key in keys:
        store.delete(key)
