from alembic import context

from database import IS_POSTGRES, engine
from models import Base

#SQLite uses create_all(). Stopping here also keeps Alembic from writing to the
#default database in backend/data/.
if not IS_POSTGRES:
    raise SystemExit("Migrations are for Postgres. Set DATABASE_URL to a postgresql:// URL.")

if context.is_offline_mode():
    raise SystemExit("Offline (--sql) migrations are not supported.")

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
