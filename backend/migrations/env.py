import os

from alembic import context
from sqlalchemy import create_engine, pool


if context.is_offline_mode():
    raise RuntimeError("Run migrations with an explicit PostgreSQL connection.")

database_url = os.getenv("DATABASE_URL")
if not database_url:
    raise RuntimeError("Set DATABASE_URL for the intended PostgreSQL database.")

engine = create_engine(database_url, poolclass=pool.NullPool)
if engine.dialect.name != "postgresql":
    raise RuntimeError("D4 migrations require PostgreSQL.")

with engine.connect() as connection:
    context.configure(connection=connection, version_table="oneshot_alembic_version")
    with context.begin_transaction():
        context.run_migrations()
