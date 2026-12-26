"""Alembic environment. Revisions are written by hand; nothing autogenerates at runtime."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import Engine

from app.db.engine import create_db_engine
from app.db.models import Base

target_metadata = Base.metadata


def _engine() -> Engine:
    engine = context.config.attributes.get("engine")
    if isinstance(engine, Engine):
        return engine
    # CLI use: create a new database file as 0600 like prepare_data_dir does (CON-I1).
    os.umask(0o077)
    return create_db_engine(os.environ.get("CAUDAL_DB_PATH", "/data/caudal.db"))


def run_migrations_online() -> None:
    with _engine().connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("offline migrations are not supported")
run_migrations_online()
