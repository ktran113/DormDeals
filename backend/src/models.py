import numpy as np
from pgvector.sqlalchemy import Vector
from sqlalchemy import (Boolean, CheckConstraint, Column, DateTime, Float, ForeignKey,
                        Index, Integer, LargeBinary, String, Text, UniqueConstraint, false, true)
from sqlalchemy.types import TypeDecorator
from sqlalchemy.ext.declarative import declarative_base
from datetime import datetime

Base = declarative_base()

#SigLIP base/16
EMBEDDING_DIM = 768


class Embedding(TypeDecorator):
    """A SigLIP vector: vector(768) on Postgres, raw float32 bytes on SQLite.

    Code reads and writes bytes on both, so the embedding scripts and
    build_index.py do not care which database they are on. The empty bytes that
    mark a failed image fetch become NULL on Postgres.
    """
    impl = LargeBinary
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(EMBEDDING_DIM))
        return dialect.type_descriptor(LargeBinary())

    def process_bind_param(self, value, dialect):
        if dialect.name == "postgresql" and isinstance(value, bytes):
            return np.frombuffer(value, dtype=np.float32) if value else None
        return value

    def process_result_value(self, value, dialect):
        if dialect.name == "postgresql" and value is not None:
            return np.asarray(value, dtype=np.float32).tobytes()
        return value

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password = Column(String, nullable=False)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, index=True)
    asin = Column(String, unique=True, index=True)  #amazon product ID
    title = Column(String, nullable=False)
    category = Column(String, index=True)
    price = Column(Float, nullable=True)
    image_url = Column(String)
    local_image_path = Column(String)  # img path
    #the listing's non-MAIN images, JSON [{"variant": "PT01", "url": ...}].
    #never embedded, so these are held-out eval queries with a known answer
    alt_image_urls = Column(Text, nullable=True)
    embedding = Column(LargeBinary, nullable=True)  # clip embedding (bytes)
    #second encoder, for the CLIP vs SigLIP comparison; 768-dim
    embedding_siglip = Column(Embedding, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


#--- student listings. Postgres only: see init_db in database.py ---

CONDITIONS = ("new", "like_new", "good", "fair")
#a fixed list, so nobody types in an address
AREAS = ("north_campus", "south_campus", "off_campus", "other")
LISTING_STATUSES = ("active", "sold")
JOB_STATUSES = ("queued", "running", "done", "failed")
#sending: a place in the recipient's daily limit is taken, the email may be out.
#sent: the send function accepted it, which delivers nothing while mailer.DELIVERS is False
DELIVERY_STATUSES = ("queued", "sending", "sent", "skipped", "failed")
MAX_SEARCH_NAME = 100
MAX_PRICE_CENTS = 1_000_000
MAX_TITLE = 100
MAX_DESCRIPTION = 2000
MAX_REASON = 500
MAX_PHOTOS = 4


def one_of(column, values):
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def user_key(**options):
    return Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), **options)


def listing_key():
    return Column(Integer, ForeignKey("listings.id", ondelete="CASCADE"), nullable=False)


#not columns on users: the deployed SQLite file has no such columns and
#create_all does not add them, so login would break
class UserVerification(Base):
    __tablename__ = "user_verifications"

    user_id = user_key(primary_key=True, autoincrement=False)
    email = Column(String, unique=True, nullable=False)  #normalised UMD address
    verified_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class UserActivity(Base):
    """When a user last made a logged-in request, to the nearest day."""
    __tablename__ = "user_activity"

    user_id = user_key(primary_key=True, autoincrement=False)
    last_seen_at = Column(DateTime, nullable=False)


class EmailToken(Base):
    __tablename__ = "email_tokens"

    id = Column(Integer, primary_key=True)
    user_id = user_key(nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False)  #SHA-256, hex
    email = Column(String, nullable=False)  #the address it was sent to
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime)


class Listing(Base):
    __tablename__ = "listings"
    __table_args__ = (
        CheckConstraint(f"length(trim(title)) > 0 AND length(title) <= {MAX_TITLE}",
                        name="ck_listings_title"),
        CheckConstraint(f"length(description) <= {MAX_DESCRIPTION}",
                        name="ck_listings_description"),
        CheckConstraint(f"price_cents >= 0 AND price_cents <= {MAX_PRICE_CENTS}",
                        name="ck_listings_price"),
        CheckConstraint(one_of("condition", CONDITIONS), name="ck_listings_condition"),
        CheckConstraint(one_of("area", AREAS), name="ck_listings_area"),
        CheckConstraint(one_of("status", LISTING_STATUSES), name="ck_listings_status"),
        Index("ix_listings_created_at_id", "created_at", "id"),
    )

    id = Column(Integer, primary_key=True)
    owner_id = user_key(nullable=False, index=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=False, default="")
    price_cents = Column(Integer, nullable=False)
    condition = Column(String, nullable=False)
    area = Column(String, nullable=False)
    status = Column(String, nullable=False, default="active", server_default="active")
    hidden = Column(Boolean, nullable=False, default=False, server_default=false())
    #of the cover photo; NULL until the worker has embedded it
    embedding = Column(Embedding, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow,
                        onupdate=datetime.utcnow)


class ListingImage(Base):
    __tablename__ = "listing_images"
    #with the unique pair, this caps a listing at MAX_PHOTOS
    __table_args__ = (
        CheckConstraint(f"position >= 0 AND position < {MAX_PHOTOS}",
                        name="ck_listing_images_position"),
        UniqueConstraint("listing_id", "position", name="uq_listing_images_position"),
    )

    id = Column(Integer, primary_key=True)
    listing_id = listing_key()
    position = Column(Integer, nullable=False)  #0 is the cover
    key = Column(String, nullable=False)  #name in the photo store


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(one_of("status", JOB_STATUSES), name="ck_jobs_status"),
        Index("ix_jobs_status_run_after", "status", "run_after"),
    )

    id = Column(Integer, primary_key=True)
    kind = Column(String, nullable=False)
    listing_id = listing_key()
    #for a send_alert job; NULL for an embed_listing job
    delivery_id = Column(Integer, ForeignKey("alert_deliveries.id", ondelete="CASCADE"))
    status = Column(String, nullable=False, default="queued", server_default="queued")
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    run_after = Column(DateTime, nullable=False, default=datetime.utcnow)
    locked_at = Column(DateTime)
    claim_token = Column(String(32))  #which claim of the job is the current one
    last_error = Column(Text)  #the error's type and place, never its message
    failed_at = Column(DateTime)
    request_id = Column(String(32))  #of the request that led to the job, for the logs
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(f"length(reason) <= {MAX_REASON}", name="ck_reports_reason"),
        UniqueConstraint("listing_id", "reporter_id", name="uq_reports_once"),
    )

    id = Column(Integer, primary_key=True)
    listing_id = listing_key()
    reporter_id = user_key(nullable=False)
    reason = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class SavedSearch(Base):
    """A photo someone wants to hear about. Only its vector is kept."""
    __tablename__ = "saved_searches"
    __table_args__ = (
        CheckConstraint(f"length(name) <= {MAX_SEARCH_NAME}", name="ck_saved_searches_name"),
        CheckConstraint(f"max_price_cents >= 0 AND max_price_cents <= {MAX_PRICE_CENTS}",
                        name="ck_saved_searches_price"),
    )

    id = Column(Integer, primary_key=True)
    user_id = user_key(nullable=False, index=True)
    name = Column(String, nullable=False)
    embedding = Column(Embedding, nullable=False)
    max_price_cents = Column(Integer)  #NULL: any price
    active = Column(Boolean, nullable=False, default=True, server_default=true())
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AlertDelivery(Base):
    """One email owed to one person about one listing.

    The row outlives the saved search and the listing, so deleting either does
    not reset the recipient's daily limit.
    """
    __tablename__ = "alert_deliveries"
    __table_args__ = (
        CheckConstraint(one_of("status", DELIVERY_STATUSES), name="ck_alert_deliveries_status"),
        UniqueConstraint("saved_search_id", "listing_id", name="uq_alert_deliveries_search"),
        UniqueConstraint("user_id", "listing_id", name="uq_alert_deliveries_user"),
        Index("ix_alert_deliveries_user_reserved", "user_id", "reserved_at"),
    )

    id = Column(Integer, primary_key=True)
    user_id = user_key(nullable=False)
    saved_search_id = Column(Integer, ForeignKey("saved_searches.id", ondelete="SET NULL"))
    listing_id = Column(Integer, ForeignKey("listings.id", ondelete="SET NULL"))
    status = Column(String, nullable=False, default="queued", server_default="queued")
    reserved_at = Column(DateTime)  #when it last took a place in the daily limit
    sent_at = Column(DateTime)
    #whether the mailer in use at the time really delivers (mailer.DELIVERS)
    delivered = Column(Boolean, nullable=False, default=False, server_default=false())
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
