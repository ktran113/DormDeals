from fastapi import FastAPI, UploadFile, File, HTTPException, Query, Depends
from fastapi.concurrency import run_in_threadpool
from typing import List, Optional
from contextlib import asynccontextmanager
import anyio
import numpy as np
import faiss
import torch
from PIL import Image, ImageOps, UnidentifiedImageError
from io import BytesIO
import os
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import defer

from auth import hash_password, verify_password, create_access_token
from database import IS_POSTGRES, SessionLocal, init_db
from models import User, Product
from embeddings_siglip import gen_embeddings, load_model
from search import FaissSearcher, PgvectorSearcher

DATA_DIR = Path(__file__).parent.parent / "data"
FRONTEND_DIR = Path(__file__).parent.parent.parent / "frontend"

searcher = None

#48 MP phone photos (8064x6048) fit under both limits
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_IMAGE_PIXELS = 60_000_000
#Pillow only tries these parsers, so a file cannot reach any of its many others.
#The JPEG one also reads the multi-picture (MPO) photos some phones save.
ACCEPTED_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")
#larger images are scaled down. A 12 MP phone photo (4032x3024) is left as is,
#and the encoder resizes everything to 224x224 anyway.
MAX_WORKING_EDGE = 4096
#a 60 MP image needs hundreds of MB while it is decoded, so one at a time
decode_limiter = anyio.CapacityLimiter(1)

@asynccontextmanager
async def lifespan(app):
    global searcher

    init_db()
    print("Database initialized!")

    #load now so the first search doesn't pay for it
    load_model()
    print("SigLIP model ready!")

    if IS_POSTGRES:
        searcher = PgvectorSearcher(SessionLocal)
        print("Searching with pgvector")
    else:
        print("Loading FAISS index...")
        searcher = FaissSearcher(
            faiss.read_index(str(DATA_DIR / "products_siglip.index")),
            np.load(str(DATA_DIR / "id_map_siglip.npy")))
        print(f"FAISS index loaded ({searcher.count()} vectors)")
    yield

#the encoder and searcher are dependencies so tests can swap in fakes
def get_encoder():
    return gen_embeddings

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
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

#One inference thread per request, parallelism across requests rather than
#inside them. torch defaults to 4 intra-op threads on this box; combined with
#run_in_threadpool that is up to 4x the concurrency in compute threads, which
#at 16 concurrent requests thrashes 8 cores and sent p95 to 7.8s — worse than
#doing the work inline. Serving wants many small inferences, not few wide ones.
torch.set_num_threads(1)

#response models
class RegisterRequest(BaseModel):
    email: str
    password: str
    name: str

class LoginRequest(BaseModel):
    email: str
    password: str

class AuthResponse(BaseModel):
    access_token: str
    user_id: int
    email: str
    name: str

class ProductResult(BaseModel):
    id: int
    title: str
    price: Optional[float]
    image_url: Optional[str]
    category: Optional[str]
    score: float

def decode_upload(contents):
    """Turn uploaded bytes into an upright RGB image, or raise a 4xx."""
    if not contents:
        raise HTTPException(400, "The file is empty.")
    if len(contents) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            413, f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")

    wrong_type = "Upload a JPEG, PNG, WEBP or GIF image."
    too_many_pixels = f"The image is over {MAX_IMAGE_PIXELS // 1_000_000} megapixels."
    try:
        #open() only reads the header, so size and format are known before decoding
        img = Image.open(BytesIO(contents), formats=ACCEPTED_FORMATS)
        width, height = img.size
        if width * height > MAX_IMAGE_PIXELS:
            raise HTTPException(413, too_many_pixels)
        #shrink before rotating and converting, which each copy the whole image
        if max(img.size) > MAX_WORKING_EDGE:
            if img.mode in ("1", "P"):
                img = img.convert("RGB")  #these would otherwise resize without smoothing
            img.thumbnail((MAX_WORKING_EDGE, MAX_WORKING_EDGE))
        #phones store photos sideways and record the rotation in EXIF
        return ImageOps.exif_transpose(img).convert("RGB")
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        raise HTTPException(413, too_many_pixels)
    except UnidentifiedImageError:
        raise HTTPException(400, wrong_type)
    except Exception:
        #Pillow raises several unrelated types on damaged files
        raise HTTPException(400, "The image is damaged and could not be read.")

#endpoints!!!
@app.get("/health")
def health(searcher = Depends(get_searcher)):
    return {"status": "ok", "indexed": searcher.count() if searcher else 0}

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
def login(request: LoginRequest):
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

@app.post("/search", response_model=List[ProductResult])
async def search(file: UploadFile = File(...), k: int = Query(5, ge=1, le=50),
                 encode = Depends(get_encoder), searcher = Depends(get_searcher)):
    #one byte past the limit is enough to know the file is too big
    contents = await file.read(MAX_UPLOAD_BYTES + 1)
    #off the event loop, so a slow file cannot stall /health and everyone else
    img = await anyio.to_thread.run_sync(decode_upload, contents, limiter=decode_limiter)

    # encoder inference is CPU-heavy; run it off the event loop so other requests aren't blocked
    embedding = await run_in_threadpool(encode, img)
    #no database connection is held until here
    return await run_in_threadpool(find_products, searcher, embedding, k)


#serve the frontend from the same origin as the API — dashboard.js uses a
#relative API_URL, so a separate static server can't reach /search at all.
#Registered last: routes declared above take precedence over the mount.
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
