from fastapi import APIRouter

from app.api.deps import SessionDep
from app.api.mapping import job_detail
from app.core.errors import ApiError
from app.schemas.common import ErrorResponse
from app.schemas.job import JobDetail
from app.storage.repositories.jobs import JobRepository

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", responses={404: {"model": ErrorResponse}})
def get_job(session: SessionDep, job_id: str) -> JobDetail:
    """One job with its full description and every place it was seen."""
    job = JobRepository(session).get(job_id)
    if job is None:
        raise ApiError(404, "job_not_found", "No job has that id")
    return job_detail(job)
