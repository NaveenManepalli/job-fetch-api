from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import Schema


class YcCompanyOut(Schema):
    """Null means not known. Nothing here is guessed."""

    id: str
    name: str
    website: str | None
    batch: str | None
    funded_year: int | None
    closed_year: int | None
    stage: str | None
    niche: str | None
    category: str | None
    field: Literal["software", "hardware", "both", "unknown"]
    field_method: Literal["stated", "inferred", "unknown"] = Field(description="inferred: read from the words that describe the company")
    email: str | None
    email_kind: Literal["jobs", "contact", "given"] | None = Field(description="jobs: published for applicants. contact: a general address. given: from your own list")
    email_page: str | None = Field(description="Where the address was published")
    careers_url: str | None
    company_id: str | None = Field(description="Its id under /companies, when its jobs are collected too")
    source: str
    site_checked_at: datetime | None
    site_note: str | None
    updated_at: datetime


class UpdateOut(Schema):
    key: str
    due: bool
    last_done_at: datetime | None
    last_result: str | None
    last_tried_at: datetime | None
    last_error: str | None


class Updates(Schema):
    days: list[str]
    time: str
    tasks: list[UpdateOut]
