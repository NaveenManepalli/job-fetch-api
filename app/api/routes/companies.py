from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import SessionDep
from app.api.mapping import company_out, job_out
from app.core.errors import ApiError
from app.schemas.common import ErrorResponse, Page
from app.schemas.company import CompanyOut
from app.schemas.job import JobOut
from app.storage.models import Company
from app.storage.repositories.companies import CompanyRepository
from app.storage.repositories.jobs import JobRepository

router = APIRouter(prefix="/companies", tags=["companies"])
PageNumber = Annotated[int, Query(ge=1, le=10_000)]
Limit = Annotated[int, Query(ge=1, le=100)]
MISSING = {404: {"model": ErrorResponse}}


def _company(session: SessionDep, company_id: str) -> Company:
    company = CompanyRepository(session).get(company_id)
    if company is None:
        raise ApiError(404, "company_not_found", "No company has that id")
    return company


@router.get("")
def list_companies(
    session: SessionDep, name: Annotated[str | None, Query(max_length=100, description="Part of the company name")] = None,
    source: Annotated[str | None, Query(max_length=40, description="Only companies with a board here, e.g. greenhouse")] = None,
    status: Literal["candidate", "verified", "unavailable"] | None = None, page: PageNumber = 1, limit: Limit = 50,
) -> Page[CompanyOut]:
    repository = CompanyRepository(session)
    rows, total = repository.find(name=name, source=source, status=status, page=page, limit=limit)
    counts = repository.open_job_counts([c.id for c in rows])
    return Page(items=[company_out(c, counts.get(c.id, 0)) for c in rows], total=total, page=page, limit=limit)


@router.get("/{company_id}", responses=MISSING)
def get_company(session: SessionDep, company_id: str) -> CompanyOut:
    company = _company(session, company_id)
    return company_out(company, CompanyRepository(session).open_job_counts([company.id]).get(company.id, 0))


@router.get("/{company_id}/jobs", responses=MISSING)
def get_company_jobs(session: SessionDep, company_id: str, status: Literal["open", "closed", "unknown", "all"] = "open", page: PageNumber = 1, limit: Limit = 20) -> Page[JobOut]:
    _company(session, company_id)
    rows, total = JobRepository(session).for_company(company_id, status=None if status == "all" else status, page=page, limit=limit)
    return Page(items=[job_out(j) for j in rows], total=total, page=page, limit=limit)
