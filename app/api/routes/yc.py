from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from app.api.deps import SessionDep
from app.core.errors import ApiError
from app.scheduler import Updater
from app.schemas.common import ErrorResponse, Page
from app.schemas.yc import UpdateOut, Updates, YcCompanyOut
from app.storage.models import UpdateTask
from app.storage.repositories.yc import YcRepository

router = APIRouter()
Text = Annotated[str | None, Query(max_length=100)]


@router.get("/yc-companies", tags=["yc companies"])
def search_yc_companies(
    session: SessionDep, q: Annotated[str | None, Query(max_length=100, description="Words in the name, niche or category")] = None, category: Text = None,
    field: Literal["software", "hardware", "both", "unknown"] | None = None, batch: Text = None, year: Annotated[int | None, Query(ge=2005, le=2100)] = None, stage: Text = None,
    has_email: bool | None = None, has_careers: bool | None = None, active: Annotated[bool | None, Query(description="false: only companies known to have closed")] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1, limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[YcCompanyOut]:
    """Searches the saved YC companies. Never uses the internet."""
    rows, total = YcRepository(session).find(q=q, category=category, field=field, batch=batch, year=year, stage=stage, has_email=has_email, has_careers=has_careers, active=active, page=page, limit=limit)
    return Page(items=[YcCompanyOut.model_validate(r) for r in rows], total=total, page=page, limit=limit)


@router.get("/yc-companies/{company_id}", tags=["yc companies"], responses={404: {"model": ErrorResponse}})
def get_yc_company(session: SessionDep, company_id: str) -> YcCompanyOut:
    row = YcRepository(session).get(company_id)
    if row is None:
        raise ApiError(404, "company_not_found", "No YC company has that id")
    return YcCompanyOut.model_validate(row)


@router.get("/updates", tags=["updates"])
def get_updates(request: Request, session: SessionDep) -> Updates:
    """When the database is updated, and how the last updates went."""
    updater: Updater = request.app.state.updater
    due, known = updater.due(), {t.key: t for t in session.query(UpdateTask)}
    settings = request.app.state.settings
    return Updates(days=settings.update_days, time=f"{settings.update_time:%H:%M}", tasks=[
        UpdateOut(key=k, due=k in due, **{c: getattr(known.get(k), c, None) for c in ("last_done_at", "last_result", "last_tried_at", "last_error")}) for k in updater.tasks])
