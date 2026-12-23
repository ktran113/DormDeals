from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from pathlib import Path
import os
from dotenv import load_dotenv
from models import Base

load_dotenv()

#DB lives in backend/data/ with the other generated artifacts, anchored to this file so CWD doesn't matter
#the env var overrides it: a Postgres URL in production, a temp file in tests
DATABASE_URL = os.getenv(
    "DATABASE_URL", f"sqlite:///{Path(__file__).parent.parent / 'data' / 'dorm_deals.db'}")

#managed providers hand out postgres:// or postgresql://, which SQLAlchemy
#would open with psycopg2. This project installs psycopg 3.
for prefix in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(prefix):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len(prefix):]

IS_POSTGRES = DATABASE_URL.startswith("postgresql")

if IS_POSTGRES:
    #a connection is only held for a query, never during inference, so a few
    #are enough and stay under the caps of small managed plans. pre_ping and
    #recycle replace connections the server dropped while it slept.
    options = {"pool_size": 5, "max_overflow": 5,
               "pool_pre_ping": True, "pool_recycle": 300}
else:
    #need check_same_thread=False to work with FastAPI
    options = {"connect_args": {"check_same_thread": False}}

engine = create_engine(DATABASE_URL, **options)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db():
    #SQLite only, for local use and the offline pipeline. The Postgres schema
    #comes from Alembic: run `alembic upgrade head` from backend/src/.
    if not IS_POSTGRES:
        Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
