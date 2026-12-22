"""Alembic environment.

At runtime the database path is passed in by ``audioarr.db.migrate``. When Alembic is called
from the command line (``uv run alembic ...``) it falls back to the configured ``AUDIOARR_*``
environment.
"""

from pathlib import Path
from typing import Any, Literal

from alembic import context
from alembic.autogenerate.api import AutogenContext
from sqlalchemy import create_engine

from audioarr.config import Settings
from audioarr.db import models  # noqa: F401 - registers all tables on Base.metadata
from audioarr.db.base import Base
from audioarr.db.columns import StrEnumType, UTCDateTime

target_metadata = Base.metadata


def _database_path() -> Path:
    path = context.config.attributes.get("database_path")
    return Path(path) if path else Settings().database_path


def _render_item(type_: str, obj: Any, autogen_context: AutogenContext) -> str | Literal[False]:
    """Write our column types as the plain types they are stored as.

    Migrations must stay valid when the application code changes, so they never import it.
    """
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    if type_ == "type" and isinstance(obj, StrEnumType):
        return f"sa.String(length={obj.length})"
    return False


def run_migrations_offline() -> None:
    context.configure(
        url=f"sqlite:///{_database_path()}",
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
        render_item=_render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(f"sqlite:///{_database_path()}")
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                # SQLite cannot ALTER most things in place; batch mode rebuilds the table.
                render_as_batch=True,
                render_item=_render_item,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
