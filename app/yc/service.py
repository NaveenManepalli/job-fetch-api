"""Keeps the YC table up to date: the list itself, then each company's own website."""

import asyncio
import csv
import logging
import re
from collections.abc import Callable
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.core.endpoints import PROVIDERS
from app.core.http import FetchError, Fetcher, Refused, new_client, public_address
from app.registry.links import BoardLink
from app.registry.register import register
from app.storage.database import Database
from app.storage.models import Source, YcCompany, utcnow
from app.storage.repositories.yc import YcRepository
from app.yc import wikidata
from app.yc.sites import SiteAnswer, SiteReader

log = logging.getLogger("jobfetch.yc")
NO_CONTACT = "not refreshed: Wikidata only answers programs that say who runs them. Put an email or web address in JOBFETCH_CONTACT"
SITE_AGE = timedelta(days=30)
SITES_AT_ONCE, SITES_PER_RUN, SECONDS_PER_SITE = 8, 200, 60
COLUMNS = ("name", "website", "batch", "funded_year", "stage", "niche", "category", "field", "email", "careers_url")


def read_csv(path: Path) -> list[dict]:
    """The user's own list. Every wrong line is named, and then nothing is saved."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            lines = list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise RuntimeError(f"{path} can't be read as a CSV file: {e}") from e
    if not lines or "name" not in lines[0]:
        raise RuntimeError(f"the first line must name the columns. Known: {', '.join(COLUMNS)}. Only name is required")
    rows, wrong = [], []
    for n, line in enumerate(lines, 2):
        row: dict = {c: (line.get(c) or "").strip() or None for c in COLUMNS}
        if not any(row.values()):
            continue
        problems = [] if row["name"] else ["no name"]
        for column in ("website", "careers_url"):
            if row[column]:
                row[column] = row[column] if "//" in row[column] else f"https://{row[column]}"
                if not re.fullmatch(r"https?://[\w-]+(\.[\w-]+)+(:\d+)?([/?#]\S*)?", row[column]):
                    problems.append(f"{column} is not a link")
        if row["email"] and not re.fullmatch(r"[^@\s,;<>]+@[\w-]+(\.[\w-]+)+", row["email"]):
            problems.append("email is not an address")
        if row["field"] and (field := row["field"].lower()) not in ("software", "hardware", "both"):
            problems.append("field must be software, hardware or both")
        elif row["field"]:
            row |= {"field": field, "field_method": "stated"}
        year = row["funded_year"] or (m[0] if (m := re.search(r"20\d\d", row["batch"] or "")) else None)
        if year and not re.fullmatch(r"20\d\d", year):
            problems.append("funded_year must be a year")
        row["funded_year"] = int(year) if year and not problems else None
        if row["email"]:
            row["email_kind"] = "given"
        if any(len(row[c] or "") > most for c, most in (("name", 255), ("category", 255), ("email", 255), ("batch", 40), ("stage", 40))):
            problems.append("a value is too long")
        wrong += [f"line {n}: {p}" for p in problems]
        rows.append(row)
    if wrong:
        raise RuntimeError("nothing was saved. " + "; ".join(wrong[:10]))
    return rows


class YcService:
    def __init__(self, database: Database, *, contact: str | None = None, client: Callable[[], httpx.AsyncClient] = new_client, **fetcher_options: object) -> None:
        self.database, self.contact, self._client, self._options = database, contact, client, {"is_public": public_address} | fetcher_options

    def _db(self, work: Callable[[YcRepository], object]):  # noqa: ANN202
        def run() -> object:
            with self.database.session() as session:
                return work(YcRepository(session))

        return asyncio.to_thread(run)

    async def update_list(self) -> str:
        """First asks what changed. When nothing did, that is all."""
        if not self.contact:
            return NO_CONTACT
        async with self._client() as client:
            http = Fetcher(client, PROVIDERS["wikidata"], contact=self.contact, **self._options)
            listed, saved = await wikidata.revisions(http), await self._db(lambda r: r.revisions())
            changed = [ref for ref, revision in listed.items() if saved.get(ref) != revision]
            if not changed:
                return f"nothing changed in {len(listed)} companies"
            rows = await wikidata.read(http, changed)
        added, updated = await self._db(lambda r: r.save(rows, "wikidata"))
        return f"{added} new and {updated} updated, of {len(listed)} companies"

    async def check_sites(self, *, company_id: str | None = None, max_age: timedelta = SITE_AGE, limit: int = SITES_PER_RUN) -> str:
        todo = await self._db(lambda r: r.sites_to_check(max_age, limit, company_id))
        if not todo:
            return "no website needs a check"
        slots, saving, linking = asyncio.Semaphore(SITES_AT_ONCE), asyncio.Lock(), asyncio.Lock()
        open_sources, linked = await asyncio.to_thread(self._open_sources), []

        async def one(client: httpx.AsyncClient, id_: str, name: str, website: str) -> SiteAnswer:
            async with slots:
                try:
                    reader = SiteReader(Fetcher(client, PROVIDERS["career_pages"], retries=0, **self._options))
                    answer = await asyncio.wait_for(reader.read(website), SECONDS_PER_SITE)
                    reached = True
                except (FetchError, TimeoutError) as e:
                    answer, reached = SiteAnswer(note=str(e) or "took too long"), False
                except Exception as e:  # noqa: BLE001 - one strange website never stops the others
                    log.error("a website check failed", exc_info=e, extra={"company": id_})
                    answer, reached = SiteAnswer(note="could not be understood"), False
            async with saving:
                await self._db(lambda r: self._save(r.session.get_one(YcCompany, id_), answer, reached))
            if answer.board:
                async with linking:  # one at a time, to stay polite
                    if await self._link(client, id_, name, answer.board, open_sources):
                        linked.append(id_)
            return answer

        async with self._client() as client:
            answers = await asyncio.gather(*(one(client, *row) for row in todo))
        return (f"{len(todo)} websites checked: {sum(bool(a.careers_url) for a in answers)} careers pages, {sum(bool(a.email) for a in answers)} email addresses, "
                f"{len(linked)} with a job board we can read")

    @staticmethod
    def _save(row: YcCompany, answer: SiteAnswer, reached: bool) -> None:
        row.site_checked_at, row.site_note = utcnow(), (answer.note or "")[:255] or None
        if not reached:
            return  # what was found earlier stays
        found = asdict(answer)
        if "careers_url" not in row.own_values:
            row.careers_url = found["careers_url"]
        if "email" not in row.own_values and (answer.email or row.email_page is None or urlsplit(row.email_page).hostname != "www.wikidata.org"):
            row.email, row.email_kind, row.email_page = answer.email, answer.email_kind, answer.email_page

    def _open_sources(self) -> set[str]:
        with self.database.session() as session:
            return {s.key for s in session.query(Source) if s.enabled and not (s.paused_until and s.paused_until > utcnow())}

    async def _link(self, client: httpx.AsyncClient, id_: str, name: str, board: BoardLink, open_sources: set[str]) -> bool:
        """A company with a board we can read joins the companies whose jobs are collected."""
        if board.source not in open_sources:
            return False
        try:
            company_id, *_ = await register(self.database, client, board.url, name, found_through="yc_website", **self._options)
        except Refused:
            open_sources.discard(board.source)
            return False
        except FetchError:
            return False
        await self._db(lambda r: setattr(r.session.get_one(YcCompany, id_), "company_id", company_id))
        await self._options.get("sleep", asyncio.sleep)(1)
        return True
