from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.text import company_key, plain, slug
from app.storage.models import Company, CompanyBoard, Job


class CompanyRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, company_id: str) -> Company | None:
        return self.session.get(Company, company_id, options=[selectinload(Company.boards)])

    def find(self, *, name: str | None = None, source: str | None = None, status: str | None = None, page: int = 1, limit: int = 50) -> tuple[list[Company], int]:
        query = select(Company)
        if name:
            query = query.where(Company.normalized_name.contains(plain(name), autoescape=True))
        if source:
            query = query.where(Company.boards.any(CompanyBoard.source_key == source))
        if status:
            query = query.where(Company.status == status)
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.session.scalars(query.options(selectinload(Company.boards)).order_by(Company.normalized_name, Company.id).offset((page - 1) * limit).limit(limit))
        return list(rows), total

    def open_job_counts(self, company_ids: list[str]) -> dict[str, int]:
        rows = self.session.execute(select(Job.company_id, func.count()).where(Job.company_id.in_(company_ids), Job.status == "open").group_by(Job.company_id))
        return {company: count for company, count in rows}

    def find_board(self, source_key: str, token: str, region: str = "global") -> CompanyBoard | None:
        return self.session.scalar(select(CompanyBoard).where(CompanyBoard.source_key == source_key, CompanyBoard.token == token, CompanyBoard.region == region))

    def add_board(self, *, name: str, source_key: str, token: str, found_through: str, evidence: str, region: str = "global", careers_url: str | None = None) -> tuple[Company, bool]:
        """Registers a board. Returns its company, and whether anything was added."""
        known = self.find_board(source_key, token, region)
        if known:
            return known.company, False
        key = company_key(name)
        company = self.session.scalar(select(Company).where(Company.normalized_name == key))
        if company is None:
            company = Company(id=self._free_id(slug(name)), name=name, normalized_name=key, found_through=found_through, status="candidate")
            self.session.add(company)
        company.careers_url = company.careers_url or careers_url
        company.boards.append(CompanyBoard(source_key=source_key, token=token, region=region, evidence=evidence))
        self.session.flush()
        return company, True

    def _free_id(self, base: str) -> str:
        candidate, n = base, 1
        while self.session.get(Company, candidate):
            n += 1
            candidate = f"{base}-{n}"
        return candidate
