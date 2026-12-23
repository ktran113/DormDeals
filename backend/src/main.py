from fastapi import FastAPI, UploadFile, File, HTTPException, Query, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from typing import List, Optional, Union
from contextlib import asynccontextmanager
import anyio
import logging
import numpy as np
import faiss
import torch
import os
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import defer

import accounts
import admin
import alerts
import listings
import logs
import saved_searches
import stats
from auth import hash_password, verify_password, create_access_token
from database import IS_POSTGRES, SessionLocal, init_db
from models import User, Product
from embeddings_siglip import get_encoder, load_model
from fields import SafeStr, validation_error
from search import FaissSearcher, PgvectorSearcher
import ratelimit
import uploads

DATA_DIR = Path(__file__).parent.parent / "data"
FRONTEND_DIR = Path(__file__).parent.parent.parent / "frontend"

#student listings and email verification. Off unless asked for, and they need
#Postgres: the container's SQLite file is lost on every restart
LISTINGS_ENABLED = os.getenv("LISTINGS_ENABLED") == "1"
if LISTINGS_ENABLED and not IS_POSTGRES:
    raise RuntimeError("LISTINGS_ENABLED=1 needs a Postgres DATABASE_URL.")
#match alerts for saved searches. Off unless asked for, and they need listings
alerts.check_settings()

logs.setup()
log = logging.getLogger("api")

searcher = None

@asynccontextmanager
async def lifespan(app):
    global searcher

    logs.setup()  #again: uvicorn may have set up its own logging since import
    init_db()
    log.info("database ready")

    #load now so the first search doesn't pay for it
    load_model()
    log.info("model ready")

    if IS_POSTGRES:
        searcher = PgvectorSearcher(SessionLocal)
        log.info("searching with pgvector")
    else:
        log.info("loading the FAISS index")
        searcher = FaissSearcher(
            faiss.read_index(str(DATA_DIR / "products_siglip.index")),
            np.load(str(DATA_DIR / "id_map_siglip.npy")))
        log.info("FAISS index loaded", extra={"vectors": searcher.count()})
    yield
    #the app scaling to zero ends here, and the figures go with it
    logs.log_summary()

#the encoder and searcher are dependencies so tests can swap in fakes
def get_searcher():
    return searcher

app = FastAPI(
    title = "DormDeals",
    version = "0.1.0",
    lifespan = lifespan
)

#the frontend on Vercel is a different origin, so it has to be named here.
#ALLOWED_ORIGINS is comma-separated; localhost is always allowed.
ALLOWED_ORIGINS = ["http://localhost:8000", "http://127.0.0.1:8000"] + [
    origin.strip().rstrip("/")
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]
app.add_exception_handler(RequestValidationError, validation_error)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
#added last, so it is outermost and times the whole request
app.add_middleware(logs.RequestLog,
                   summary_every=int(os.getenv("STATS_LOG_SECONDS", "300")))

#One inference thread per request, parallelism across requests rather than
#inside them. torch defaults to 4 intra-op threads on this box; combined with
#run_in_threadpool that is up to 4x the concurrency in compute threads, which
#at 16 concurrent requests thrashes 8 cores and sent p95 to 7.8s — worse than
#doing the work inline. Serving wants many small inferences, not few wide ones.
torch.set_num_threads(1)

#response models
class RegisterRequest(BaseModel):
    email: SafeStr
    password: SafeStr
    name: SafeStr

class LoginRequest(BaseModel):
    email: SafeStr
    password: SafeStr

class AuthResponse(BaseModel):
    access_token: str
    user_id: int
    email: str
    name: str

class Health(BaseModel):
    status: str
    indexed: int
    listings: bool  #whether the student listing routes exist
    alerts: bool  #whether the saved search routes exist
    alerts_live: bool  #and alert emails are really delivered

class ProductResult(BaseModel):
    id: int
    title: str
    price: Optional[float]
    image_url: Optional[str]
    category: Optional[str]
    score: float

#endpoints!!!
@app.get("/health", response_model=Health)
def health(searcher = Depends(get_searcher)):
    return {"status": "ok", "indexed": searcher.count() if searcher else 0,
            "listings": LISTINGS_ENABLED, "alerts": alerts.ENABLED,
            "alerts_live": alerts.live()}

if LISTINGS_ENABLED:
    #for the daily check, so public and without details. Without listings there
    #is no queue, and no such route
    @app.get("/health/queue", responses={503: {"description": "Stuck or failing"}})
    def queue_health(http: Request):
        #public and several counts a call, so limited
        ratelimit.take(f"queue:{ratelimit.client_ip(http)}", ratelimit.QUEUE_CHECKS)
        found = stats.problems(stats.queue())
        return JSONResponse({"status": "unhealthy" if found else "ok"},
                            status_code=503 if found else 200)

@app.post("/register", response_model=AuthResponse)
def register(request: RegisterRequest):
    #register new account
    db = SessionLocal()
    try:
        #checks for email use under existing user
        existing_user = db.query(User).filter(User.email == request.email).first()
        if existing_user:
            raise HTTPException(
                status_code=400,
                detail="Email already registered"
            )
        hashed_password = hash_password(request.password)

        new_user = User(
            email=request.email,
            password=hashed_password,
            name=request.name
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        #creates JWT token
        access_token = create_access_token(data={"sub": str(new_user.id)})

        return AuthResponse(
            access_token=access_token,
            user_id=new_user.id,
            email=new_user.email,
            name=new_user.name
        )
    finally:
        db.close()

#handles logging in
@app.post("/login", response_model=AuthResponse)
def login(request: LoginRequest, http: Request):
    #counted up front so parallel guesses cannot slip past, and given back on
    #success, so only failures use up the limit
    attempts = f"login:{ratelimit.client_ip(http)}"
    ratelimit.take(attempts, ratelimit.LOGIN_FAILURES)
    db = SessionLocal()
    try:
        #identifies user using email
        user = db.query(User).filter(User.email == request.email).first()

        if not user:
            raise HTTPException(
                status_code=401,
                detail="Invalid email or password"
            )

        #checks password
        if not verify_password(request.password, user.password):
            raise HTTPException(
                status_code=401,
                detail="Invalid email or password"
            )

        ratelimit.give_back(attempts)

        #create JWT token
        access_token = create_access_token(data={"sub": str(user.id)})

        return AuthResponse(
            access_token=access_token,
            user_id=user.id,
            email=user.email,
            name=user.name
        )
    finally:
        db.close()

class GroupedResults(BaseModel):
    listings: List[listings.ListingResult]  #for sale by students
    catalog: List[ProductResult]  #Amazon reference items, not for sale here

def limit_search(request: Request):
    ratelimit.take(f"search:{ratelimit.client_ip(request)}", ratelimit.SEARCHES)

def find_products(searcher, embedding, k):
    """The k nearest products as API results. Blocking, so run off the event loop."""
    ranked = searcher.search(embedding, k)
    product_ids = [pid for pid, _ in ranked]

    #fetch products from DB and build response
    db = SessionLocal()
    try:
        #one IN query instead of k queries; defer skips the unused embedding blobs
        rows = db.query(Product)\
            .options(defer(Product.embedding), defer(Product.embedding_siglip))\
            .filter(Product.id.in_(product_ids))\
            .all()
        #IN returns rows in arbitrary order — restore rank order
        by_id = {p.id: p for p in rows}

        results = []
        for pid, score in ranked:
            product = by_id.get(pid)
            if product:
                results.append(ProductResult(
                    id = product.id,
                    title = product.title,
                    price = product.price,
                    image_url = product.image_url,
                    category = product.category,
                    score = score
                ))
        return results
    finally:
        db.close()

@app.post("/search", response_model=Union[List[ProductResult], GroupedResults],
          dependencies=[Depends(limit_search)])
async def search(file: UploadFile = File(...), k: int = Query(5, ge=1, le=50),
                 grouped: bool = False,
                 encode = Depends(get_encoder), searcher = Depends(get_searcher)):
    #one byte past the limit is enough to know the file is too big
    contents = await file.read(uploads.MAX_UPLOAD_BYTES + 1)
    #off the event loop, so a slow file cannot stall /health and everyone else
    img = await anyio.to_thread.run_sync(uploads.decode_upload, contents,
                                         limiter=uploads.decode_limiter)

    # encoder inference is CPU-heavy; run it off the event loop so other requests aren't blocked
    embedding = await run_in_threadpool(encode, img)
    #no database connection is held until here
    catalog = await run_in_threadpool(find_products, searcher, embedding, k)
    #a bare list by default, which is what the current frontend reads
    if not grouped:
        return catalog
    for_sale = []
    if LISTINGS_ENABLED:
        for_sale = await run_in_threadpool(listings.search_listings, embedding, k)
    return GroupedResults(listings=for_sale, catalog=catalog)


if LISTINGS_ENABLED:
    app.include_router(accounts.router)
    app.include_router(listings.router)
    app.include_router(listings.upload_router)
    app.include_router(admin.router)

if alerts.ENABLED:
    app.include_router(saved_searches.router)
    app.include_router(saved_searches.upload_router)


#serve the frontend from the same origin as the API — dashboard.js uses a
#relative API_URL, so a separate static server can't reach /search at all.
#Registered last: routes declared above take precedence over the mount.
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
