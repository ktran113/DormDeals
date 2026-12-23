from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from pathlib import Path
import os
from dotenv import load_dotenv
from models import Base, Product, User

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

#errors are logged, and must not carry the values of a query with them
engine = create_engine(DATABASE_URL, hide_parameters=True, **options)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db():
    #SQLite only, for local use and the offline pipeline. The Postgres schema
    #comes from Alembic: run `alembic upgrade head` from backend/src/.
    if not IS_POSTGRES:
        #only these two. The listing tables are Postgres only, and creating them
        #here would add them to the database file in backend/data/
        Base.metadata.create_all(bind=engine, tables=[User.__table__, Product.__table__])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
