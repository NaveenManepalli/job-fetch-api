"""Alembic's entry point. The app passes its own connection; the command line opens one from the settings."""

from alembic import context
from sqlalchemy import Connection

from app.core.config import get_settings
from app.storage.database import Database
from app.storage.models import Base


def run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


given = context.config.attributes.get("connection")
if given is not None:
    run(given)
else:
    database = Database(get_settings().database_url.get_secret_value())
    with database.engine.begin() as own:
        run(own)
