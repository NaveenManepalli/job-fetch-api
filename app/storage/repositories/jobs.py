from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.storage.models import Job


class JobRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, job_id: str) -> Job | None:
        return self.session.get(Job, job_id, options=[joinedload(Job.company), joinedload(Job.description), selectinload(Job.sources)])

    def for_company(self, company_id: str, *, status: str | None = "open", page: int = 1, limit: int = 20) -> tuple[list[Job], int]:
        query = select(Job).where(Job.company_id == company_id)
        if status:
            query = query.where(Job.status == status)
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        newest = query.options(joinedload(Job.company), selectinload(Job.sources)).order_by(Job.posted_at.desc().nulls_last(), Job.id)
        return list(self.session.scalars(newest.offset((page - 1) * limit).limit(limit))), total

    def count_open(self) -> int:
        return self.session.scalar(select(func.count()).select_from(Job).where(Job.status == "open")) or 0
