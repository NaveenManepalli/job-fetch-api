from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.text import company_key, plain, slug
from app.storage.models import YcCompany, utcnow


def host(website: str | None) -> str | None:
    if not website:
        return None
    try:
        return (urlsplit(website if "//" in website else f"https://{website}").hostname or "").removeprefix("www.") or None
    except ValueError:
        return None


class YcRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, company_id: str) -> YcCompany | None:
        return self.session.get(YcCompany, company_id)

    def revisions(self) -> dict[str, str | None]:
        return dict(self.session.execute(select(YcCompany.source_ref, YcCompany.source_revision).where(YcCompany.source_ref.is_not(None))).all())

    def find(self, *, q: str | None = None, category: str | None = None, field: str | None = None, batch: str | None = None, year: int | None = None, stage: str | None = None,
             has_email: bool | None = None, has_careers: bool | None = None, active: bool | None = None, page: int = 1, limit: int = 50) -> tuple[list[YcCompany], int]:
        query, t = select(YcCompany), YcCompany
        for word in (q or "").split():
            name = [t.normalized_name.contains(plain(word), autoescape=True)] if plain(word) else []
            query = query.where(or_(*name, *(c.icontains(word, autoescape=True) for c in (t.niche, t.category))))
        for column, text in ((t.category, category), (t.batch, batch), (t.stage, stage)):
            if text:
                query = query.where(column.icontains(text, autoescape=True))
        if field:
            query = query.where(t.field.in_([field, "both"] if field in ("software", "hardware") else [field]))
        if year:
            query = query.where(t.funded_year == year)
        for column, wanted in ((t.email, has_email), (t.careers_url, has_careers)):
            if wanted is not None:
                query = query.where(column.is_not(None) if wanted else column.is_(None))
        if active is not None:
            query = query.where(t.closed_year.is_(None) if active else t.closed_year.is_not(None))
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        return list(self.session.scalars(query.order_by(t.normalized_name, t.id).offset((page - 1) * limit).limit(limit))), total

    def save(self, rows: list[dict], source: str, *, own: bool = False) -> tuple[int, int]:
        """Adds or updates companies. `own` values come from the user: they win, and later updates keep them. Returns added and changed."""
        known = list(self.session.scalars(select(YcCompany)))
        by_ref = {c.source_ref: c for c in known if c.source_ref}
        by_host = {h: c for c in known if (h := host(c.website))}
        by_name: dict[str, list[YcCompany]] = {}
        for c in known:
            by_name.setdefault(c.normalized_name, []).append(c)
        added = changed = 0
        for row in rows:
            key, site = company_key(row["name"]), host(row.get("website"))
            # The same name with another website is another company.
            row_company = by_ref.get(row.get("source_ref")) or by_host.get(site) or next((c for c in by_name.get(key, []) if not site or not c.website), None)
            if row_company and row.get("source_ref") and row_company.source_ref not in (None, row["source_ref"]):
                row_company = None
            if row_company is None:
                row_company = YcCompany(id=self._free_id(slug(row["name"])), name=row["name"], normalized_name=key, source=source, own_values=[], field="unknown", field_method="unknown")
                self.session.add(row_company)
                by_name.setdefault(key, []).append(row_company)
                added += 1
            else:
                changed += 1
            for column, value in row.items():
                if own:
                    if value is None:
                        continue
                    if column != "name":
                        row_company.own_values = sorted({*row_company.own_values, column})
                elif column in row_company.own_values or (value is None and column in ("website", "email")):
                    continue
                elif column in ("email", "email_kind", "email_page") and row_company.email_kind == "jobs":
                    continue
                if column == "website" and host(value) != host(row_company.website):
                    row_company.site_checked_at = None
                setattr(row_company, column, value)
            row_company.normalized_name = company_key(row_company.name)
            if site:
                by_host[site] = row_company
            self.session.flush()
        return added, changed

    def sites_to_check(self, max_age: timedelta, limit: int, company_id: str | None = None) -> list[tuple[str, str, str]]:
        t = YcCompany
        query = select(t.id, t.name, t.website).where(t.website.is_not(None))
        if company_id:
            query = query.where(t.id == company_id)
        else:
            query = query.where(t.closed_year.is_(None), or_(t.site_checked_at.is_(None), t.site_checked_at < utcnow() - max_age))
        return [tuple(r) for r in self.session.execute(query.order_by(t.site_checked_at.nulls_first(), t.id).limit(limit))]

    def _free_id(self, base: str) -> str:
        candidate, n = base, 1
        while self.session.get(YcCompany, candidate):
            n += 1
            candidate = f"{base}-{n}"
        return candidate
