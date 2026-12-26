from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from app.monitoring.health import check

router = APIRouter(tags=["health"])


class Health(BaseModel):
    service: Literal["job-fetch"] = "job-fetch"
    version: str
    status: Literal["ok", "down"]
    database: Literal["ok", "down"]
    schema_revision: str | None
    uptime_seconds: int
    companies: int | None
    open_jobs: int | None


@router.get("/health", response_model=Health, responses={503: {"model": Health, "description": "The database can't be used"}})
def health(request: Request, response: Response) -> Health:
    """Is the service working? Never needs a key."""
    report = Health(**check(request.app.state.database, request.app.state.started))
    response.status_code = 200 if report.status == "ok" else 503
    response.headers["Cache-Control"] = "no-store"
    return report
