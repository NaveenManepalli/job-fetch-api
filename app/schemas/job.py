from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import Schema


class Experience(Schema):
    min_years: float | None
    max_years: float | None
    category: str
    method: Literal["stated", "inferred", "unknown"] = Field(description="stated: the post says it. inferred: a guess from other words. unknown: the post does not say")
    evidence: str | None = Field(description="The words of the post this comes from")
    confidence: float = Field(ge=0, le=1)


class JobSourceOut(Schema):
    source: str
    url: str
    first_seen_at: datetime
    last_seen_at: datetime


class JobOut(Schema):
    id: str
    title: str
    company: str
    company_id: str
    role_family: str | None
    team: str | None
    locations: list[str]
    country: str | None
    work_mode: Literal["remote", "hybrid", "onsite", "unknown"]
    employment_type: str | None
    salary: str | None
    skills: list[str]
    experience: Experience
    status: Literal["open", "closed", "unknown"]
    apply_url: str
    sources: list[JobSourceOut]
    posted_at: datetime | None
    valid_through: date | None
    first_seen_at: datetime
    last_seen_at: datetime
    last_verified_at: datetime | None


class JobDetail(JobOut):
    description: str | None
