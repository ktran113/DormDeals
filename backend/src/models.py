import numpy as np
from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, Integer, String, Float, DateTime, LargeBinary, Text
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
