from datetime import datetime

from app.schemas.common import Schema


class BoardOut(Schema):
    source: str
    token: str
    region: str
    status: str
    evidence: str | None
    verified_at: datetime | None
    last_checked_at: datetime | None
    last_success_at: datetime | None
    last_error: str | None


class CompanyOut(Schema):
    id: str
    name: str
    domain: str | None
    careers_url: str | None
    status: str
    found_through: str
    open_jobs: int
    boards: list[BoardOut]
    updated_at: datetime
