"""Turns database rows into API answers, in one place, so table changes don't leak into the API."""

from app.schemas.company import BoardOut, CompanyOut
from app.schemas.job import Experience, JobDetail, JobOut, JobSourceOut
from app.schemas.source import SourceHealth, SourceOut, State
from app.storage.models import Company, Job, Source, utcnow


def job_out(job: Job) -> JobOut:
    return JobOut(
        id=job.id, title=job.title, company=job.company.name, company_id=job.company_id, role_family=job.role_family, team=job.team,
        locations=job.locations, country=job.country, work_mode=job.work_mode, employment_type=job.employment_type, salary=job.salary, skills=job.skills,
        experience=Experience(min_years=job.experience_min, max_years=job.experience_max, category=job.experience_category, method=job.experience_method,
                              evidence=job.experience_evidence, confidence=job.experience_confidence),
        status=job.status, apply_url=job.apply_url,
        sources=[JobSourceOut(source=s.source_key, url=s.url, first_seen_at=s.first_seen_at, last_seen_at=s.last_seen_at) for s in job.sources],
        posted_at=job.posted_at, valid_through=job.valid_through, first_seen_at=job.first_seen_at, last_seen_at=job.last_seen_at, last_verified_at=job.last_verified_at,
    )


def job_detail(job: Job) -> JobDetail:
    return JobDetail(**job_out(job).model_dump(), description=job.description.body if job.description else None)


def company_out(company: Company, open_jobs: int) -> CompanyOut:
    return CompanyOut(
        id=company.id, name=company.name, domain=company.domain, careers_url=company.careers_url, status=company.status, found_through=company.found_through,
        open_jobs=open_jobs, updated_at=company.updated_at,
        boards=[BoardOut(source=b.source_key, token=b.token, region=b.region, status=b.status, evidence=b.evidence, verified_at=b.verified_at,
                         last_checked_at=b.last_checked_at, last_success_at=b.last_success_at, last_error=b.last_error) for b in company.boards],
    )


def source_out(source: Source, built: frozenset[str]) -> SourceOut:
    return SourceOut(key=source.key, label=source.label, priority=source.priority, kind=source.kind, access=source.access, access_note=source.access_note,
                     enabled=source.enabled, built=source.key in built)


def source_health(source: Source, built: frozenset[str]) -> SourceHealth:
    state: State
    if source.key not in built:
        state = "not_built"
    elif not source.enabled:
        state = "off"
    elif source.paused_until and source.paused_until > utcnow():
        state = "paused"
    elif source.consecutive_failures:
        state = "failing"
    else:
        state = "ok" if source.last_success_at else "never_run"
    return SourceHealth(key=source.key, state=state, last_success_at=source.last_success_at, last_failure_at=source.last_failure_at, last_error=source.last_error,
                        consecutive_failures=source.consecutive_failures, paused_until=source.paused_until)
