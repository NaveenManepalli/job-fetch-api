import logging
import time

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.storage.database import Database
from app.storage.models import Company
from app.storage.repositories.jobs import JobRepository

log = logging.getLogger("jobfetch.health")


def check(database: Database, started: float) -> dict:
    report = {"version": __version__, "uptime_seconds": int(time.monotonic() - started), "schema_revision": None, "companies": None, "open_jobs": None}
    try:
        with database.session() as session:
            report |= {"companies": session.scalar(select(func.count()).select_from(Company)), "open_jobs": JobRepository(session).count_open()}
        return report | {"schema_revision": database.revision(), "status": "ok", "database": "ok"}
    except SQLAlchemyError as e:
        # The reason goes to the log only: it can name the server and the user.
        log.error("health check failed", exc_info=e)
        return report | {"companies": None, "open_jobs": None, "status": "down", "database": "down"}
