import asyncio
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import delete, func, select
from web import Web, is_public, no_wait

from app.acquisition.connectors.base import Connector, Listing, RawJob
from app.acquisition.manager import Collector, Report
from app.core.http import FetchError, NotFound, Refused
from app.registry.links import BoardLink, board_from_url
from app.registry.register import register
from app.registry.seed import seed
from app.storage.database import Database
from app.storage.models import AcquisitionRun, Company, CompanyBoard, Job, JobVerification, Source, utcnow
from app.storage.repositories.companies import CompanyRepository

ALL = timedelta(0)


class Fake(Connector):
    """A source whose boards answer with what the test says: job keys, a listing or an error."""

    def __init__(self, key: str, boards: dict[str, object]) -> None:
        self.key, self.boards, self.asked, self.known = key, boards, [], {}

    async def fetch(self, board, http, known) -> Listing:  # noqa: ANN001
        self.asked.append(board.token)
        self.known[board.token] = known
        answer = self.boards[board.token]
        if isinstance(answer, Exception):
            raise answer
        jobs = [a if isinstance(a, RawJob) else job(a) for a in answer]
        return Listing(jobs, {j.key for j in jobs})


def job(key: str, **more: object) -> RawJob:
    return RawJob(**({"key": key, "title": f"Engineer {key}", "url": f"https://a.com/{key}", "locations": ["Pune"], "description": f"text {key}"} | more))


@pytest.fixture
def two(database: Database) -> tuple[Database, Fake, Fake, Collector]:
    seed(database)
    a, b = Fake("greenhouse", {"one": ["1", "2"], "two": ["3"]}), Fake("lever", {"three": ["4"]})
    with database.session() as s:
        s.execute(delete(CompanyBoard))
        s.execute(delete(Company))
        for source, token in (("greenhouse", "one"), ("greenhouse", "two"), ("lever", "three")):
            CompanyRepository(s).add_board(name=token.title(), source_key=source, token=token, found_through="test", evidence="x")
    return database, a, b, Collector(database, connectors={"greenhouse": a, "lever": b}, sleep=no_wait)


def go(collector: Collector, **options: object) -> Report:
    return asyncio.run(collector.collect(**({"max_age": ALL} | options)))


def statuses(database: Database) -> dict[str, str]:
    with database.session() as s:
        return {i.rsplit("-", 1)[1]: st for i, st in s.execute(select(Job.id, Job.status))}


def test_jobs_are_added_kept_closed_and_listed_again(two) -> None:  # noqa: ANN001
    db, a, _, c = two
    r = go(c)
    assert (r.read, r.found, r.added, r.closed, r.failed) == (3, 4, 4, 0, [])
    a.boards["one"] = [job("2", title="Staff Engineer", description=None)]
    r = go(c)
    assert (r.added, r.closed) == (0, 1) and statuses(db) == {"1": "closed", "2": "open", "3": "open", "4": "open"}
    with db.session() as s:
        changed = s.get(Job, "greenhouse-one-2")
        assert changed.title == "Staff Engineer" and changed.description.body == "text 2", "a description that was not read again stays"
        assert s.get(Company, "one").status == "verified"
    a.boards["one"] = ["1", "2"]
    go(c)
    with db.session() as s:
        assert s.get(Job, "greenhouse-one-1").closed_at is None
        assert s.scalars(select(JobVerification.status).order_by(JobVerification.id)).all() == ["closed", "open"]
        assert set(s.scalars(select(AcquisitionRun.status))) == {"ok"}


def test_one_failure_stops_nothing_else(two) -> None:  # noqa: ANN001
    db, a, b, c = two
    go(c)
    a.boards["one"], b.boards["three"] = FetchError("HTTP 500", 500), KeyError("secret detail")
    r = go(c)
    assert r.read == 1 and sorted(r.failed) == ["One (greenhouse): HTTP 500", "Three (lever): unexpected answer (KeyError)"]
    assert set(statuses(db).values()) == {"open"}, "saved jobs stay when a board can't be read"
    a.asked.clear()
    go(c, max_age=timedelta(minutes=1))
    assert a.asked == [], "a failing board is left alone for 30 minutes"


def test_a_board_that_suddenly_shows_nothing_is_asked_twice(two) -> None:  # noqa: ANN001
    db, a, _, c = two
    go(c)
    a.boards["one"] = []
    assert "asked again" in go(c).failed[0] and statuses(db)["1"] == "open"
    assert go(c).closed == 2 and statuses(db)["1"] == "closed"


def test_a_refusal_pauses_the_whole_source_and_a_missing_board_only_itself(two) -> None:  # noqa: ANN001
    db, a, b, c = two
    a.boards |= {"one": NotFound("not found (HTTP 404)", 404)}
    b.boards["three"] = Refused("the site refused the request (HTTP 429)", 429, 7200)
    r = go(c)
    assert r.read == 1 and "refused" in r.skipped["lever"]
    with db.session() as s:
        assert s.get(Source, "greenhouse").consecutive_failures == 0
        assert s.scalar(select(CompanyBoard.status).where(CompanyBoard.token == "one")) == "unavailable"
        assert timedelta(hours=1.9) < s.get(Source, "lever").paused_until - utcnow() < timedelta(hours=2.1)
    b.asked.clear()
    assert "paused until" in go(c).skipped["lever"] and b.asked == []


def test_switched_off_sources_and_fresh_boards_are_not_asked(two) -> None:  # noqa: ANN001
    db, a, b, c = two
    with db.session() as s:
        s.get(Source, "lever").enabled = False
    assert go(c).skipped == {"lever": "switched off"} and b.asked == []
    a.asked.clear()
    go(c, max_age=timedelta(hours=6))
    assert a.asked == []
    go(c, company_id="two")
    assert a.asked == ["two"]


def test_closing_dates_and_boards_unread_for_a_week(two) -> None:  # noqa: ANN001
    db, a, b, c = two
    a.boards["one"] = [job("1", valid_through=date(2020, 1, 1)), job("2", valid_through=date(2999, 1, 1))]
    go(c)
    assert statuses(db)["1"] == "closed" and statuses(db)["2"] == "open"
    with db.session() as s:
        s.scalar(select(CompanyBoard).where(CompanyBoard.token == "three")).last_success_at = utcnow() - timedelta(days=8)
    b.boards["three"] = FetchError("timed out")
    go(c)
    assert statuses(db)["4"] == "unknown"
    b.boards["three"] = ["4"]
    go(c)
    assert statuses(db)["4"] == "open"


def test_a_board_is_saved_completely_or_not_at_all(two) -> None:  # noqa: ANN001
    db, a, _, c = two
    a.boards["one"] = [job("1"), job("2", title=None)]
    assert len(go(c).failed) == 1 and set(statuses(db)) == {"3", "4"}
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(AcquisitionRun).where(AcquisitionRun.status == "failed")) == 1


def test_links() -> None:
    known = {
        "https://boards.greenhouse.io/acme/jobs/1": BoardLink("greenhouse", "acme"), "https://job-boards.eu.greenhouse.io/acme": BoardLink("greenhouse", "acme"),
        "https://boards.greenhouse.io/embed/job_board?for=acme": BoardLink("greenhouse", "acme"), "https://jobs.eu.lever.co/acme/1": BoardLink("lever", "acme", "eu"),
        "https://jobs.ashbyhq.com/Acme%20Labs": None, "https://jobs.ashbyhq.com/acme": BoardLink("ashby", "acme"), "https://apply.workable.com/acme-1/j/AB/": BoardLink("workable", "acme-1"),
        "https://acme.workable.com/": BoardLink("workable", "acme"), "https://apply.workable.com/j/AB": None, "https://evil.com/jobs.lever.co/acme": None, "ftp://jobs.lever.co/acme": None, "https://[bad": None,
    }
    assert {u: board_from_url(u) for u in known} == known


def test_adding_a_company_needs_a_board_that_works(database: Database) -> None:
    seed(database)
    row = {"id": "x", "text": "Dev", "hostedUrl": "https://jobs.lever.co/newco/x", "categories": {}}
    web = Web({"https://api.lever.co/v0/postings/newco?mode=json": [row], "https://api.lever.co/v0/postings/empty?mode=json": []})

    async def add(url: str) -> tuple[str, int, bool]:
        async with web.client() as client:
            return await register(database, client, url, "New Co", sleep=no_wait, is_public=is_public)

    assert asyncio.run(add("https://jobs.lever.co/newco")) == ("new-co", 1, True)
    assert asyncio.run(add("https://jobs.lever.co/newco/x")) == ("new-co", 1, False)
    for bad in ("https://jobs.lever.co/empty", "https://jobs.lever.co/nobody", "https://example.com/careers", "not a link"):
        with pytest.raises(FetchError):
            asyncio.run(add(bad))
    with database.session() as s:
        assert s.scalar(select(func.count()).select_from(Company).where(Company.found_through == "added_by_hand")) == 1


def test_a_real_connector_end_to_end_through_the_collector(two) -> None:  # noqa: ANN001
    db, *_ = two
    web = Web({"https://api.lever.co/v0/postings/three?mode=json": httpx.Response(403)})
    r = asyncio.run(Collector(db, client=web.client, sleep=no_wait).collect(["lever"], max_age=ALL))
    assert "refused" in r.skipped["lever"] and web.asked == ["https://api.lever.co/v0/postings/three?mode=json"]
