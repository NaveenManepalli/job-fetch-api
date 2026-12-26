import asyncio
from datetime import datetime, time, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import delete, select
from test_collecting import ALL
from web import Web, is_public, no_wait

from app.acquisition.manager import Collector
from app.core.config import Settings
from app.registry.links import BoardLink, board_from_url
from app.registry.seed import seed
from app.scheduler import Updater, last_slot
from app.storage.database import Database
from app.storage.models import CompanyBoard, Job, UpdateTask, YcCompany, utcnow
from app.storage.repositories.yc import YcRepository
from app.yc.fields import infer_field
from app.yc.service import YcService, read_csv
from app.yc.sites import careers_link, find_board, find_email, owner


def item(value: object, **qualifiers: object) -> dict:
    q = {k: [{"datavalue": {"value": v}}] for k, v in qualifiers.items()}
    return {"rank": "normal", "mainsnak": {"datavalue": {"value": value}}, **({"qualifiers": q} if q else {})}


def ref(i: str) -> dict:
    return item({"id": i})


class Wikidata:
    """Answers like Wikidata's API for a few pretend companies."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.labels = {"Q900": "Y Combinator Winter 2013", "Q1": "business", "Q2": "software industry"}
        self.entities = {
            "Q10": {"lastrevid": 1, "labels": {"en": {"value": "Acme"}}, "descriptions": {"en": {"value": "online tool for invoices"}},
                    "claims": {"P1344": [ref("Q900")], "P31": [ref("Q1")], "P452": [ref("Q2")], "P856": [item("http://acme.com/")]}},
            "Q11": {"lastrevid": 1, "labels": {"en": {"value": "Quiet Co"}}, "descriptions": {"en": {"value": "company"}},
                    "claims": {"P1951": [item({"id": "Q2616400"}, P585={"time": "+2009-01-01T00:00:00Z"})], "P31": [ref("Q1")], "P576": [item({"time": "+2012-00-00T00:00:00Z"})]}},
        }

    def answer(self, request: httpx.Request) -> httpx.Response:
        p = {k: v[0] for k, v in parse_qs(urlsplit(str(request.url)).query).items()}
        self.asked.append(p)
        if p["action"] == "query":
            found = {"Q900": {"lastrevid": 5}} if "P664" in p["gsrsearch"] else self.entities
            return httpx.Response(200, json={"query": {"pages": [{"title": k, "lastrevid": e["lastrevid"]} for k, e in found.items()]}})
        ids = p["ids"].split("|")
        return httpx.Response(200, json={"entities": {i: self.entities.get(i) or {"labels": {"en": {"value": self.labels[i]}}} for i in ids}})

    def service(self, database: Database) -> YcService:
        return YcService(database, contact="test@example.com", client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.answer)), sleep=no_wait, is_public=is_public)


def rows(database: Database) -> dict[str, YcCompany]:
    with database.session() as s:
        return {c.id: c for c in s.scalars(select(YcCompany))}


def test_the_list_is_read_once_and_then_only_what_changed(database: Database) -> None:
    wiki = Wikidata()
    yc = wiki.service(database)
    assert asyncio.run(yc.update_list()) == "2 new and 0 updated, of 2 companies"
    found = rows(database)
    acme, quiet = found["acme"], found["quiet"] if "quiet" in found else found["quiet-co"]
    assert (acme.batch, acme.funded_year, acme.niche, acme.category, acme.field, acme.field_method) == ("Winter 2013", 2013, "online tool for invoices", "software industry", "software", "inferred")
    assert (quiet.batch, quiet.funded_year, quiet.closed_year, quiet.niche, quiet.stage, quiet.email, quiet.field) == (None, 2009, 2012, None, None, None, "unknown"), "unknown stays empty"

    wiki.asked.clear()
    assert asyncio.run(yc.update_list()) == "nothing changed in 2 companies"
    assert [a["action"] for a in wiki.asked] == ["query", "query"], "no company was read again"

    wiki.entities["Q10"] |= {"lastrevid": 2, "descriptions": {"en": {"value": "makes drones"}}}
    assert asyncio.run(yc.update_list()) == "0 new and 1 updated, of 2 companies"
    assert wiki.asked[-2]["ids"] == "Q10" and rows(database)["acme"].niche == "makes drones"


def test_nobody_is_asked_without_saying_who_we_are(database: Database) -> None:
    web = Web()
    assert asyncio.run(YcService(database, client=web.client).update_list()).startswith("not refreshed") and web.asked == []


def test_the_starting_list_fills_an_empty_table_once(database: Database) -> None:
    seed(database)
    first = rows(database)
    assert len(first) > 100 and first["airbnb"].website == "https://www.airbnb.com/" and all(c.stage is None for c in first.values())
    add(database, airbnb="https://www.airbnb.com")
    seed(database)
    assert len(rows(database)) == len(first)


def test_an_empty_or_failed_answer_changes_nothing(database: Database) -> None:
    wiki = Wikidata()
    yc = wiki.service(database)
    asyncio.run(yc.update_list())
    wiki.entities = {}
    with pytest.raises(Exception, match="can't be right"):
        asyncio.run(yc.update_list())
    assert len(rows(database)) == 2


def test_own_list(database: Database, tmp_path: Path) -> None:
    wiki = Wikidata()
    yc = wiki.service(database)
    asyncio.run(yc.update_list())
    file = tmp_path / "mine.csv"
    file.write_text("name,website,batch,stage,niche,field,email\nAcme Inc,acme.com,,Seed,my words,Hardware,jobs@acme.com\nNew One,new.dev,Summer 2025,Pre-seed,,,\nAcme,other.org,,,,,\n", encoding="utf-8")
    with database.session() as s:
        assert YcRepository(s).save(read_csv(file), "own_list", own=True) == (2, 1)
    wiki.entities["Q10"]["lastrevid"] = 9
    asyncio.run(yc.update_list())
    found = rows(database)
    assert (found["acme"].stage, found["acme"].niche, found["acme"].field, found["acme"].field_method, found["acme"].email) == ("Seed", "my words", "hardware", "stated", "jobs@acme.com")
    assert (found["new-one"].funded_year, found["new-one"].stage) == (2025, "Pre-seed") and found["acme-2"].website == "https://other.org"
    for bad in ("title\nx\n", "name,email\nA,not an address\n", "name,website\nA,javascript://x y\n", "name,field\nA,food\n", ""):
        file.write_text(bad, encoding="utf-8")
        with pytest.raises(RuntimeError):
            read_csv(file)


def test_emails_are_only_ever_found_and_never_made_up() -> None:
    def email(page: str, careers: bool = False) -> tuple[str, str] | None:
        return find_email(page, "acme.com", careers=careers)

    assert email("<p>hello@acme.com or careers@acme.com</p>") == ("careers@acme.com", "jobs")
    assert email('<a href="mailto:jobs%40acme.com?subject=x">Write</a>') == ("jobs@acme.com", "jobs")
    assert email("<p>hello@acme.com</p>") == ("hello@acme.com", "contact")
    assert email('<p>To apply, send your CV to <a href="mailto:ann@acme.com">Ann</a></p>', careers=True) == ("ann@acme.com", "jobs")
    assert email("<p>Ann, our founder: ann@acme.com</p>") is None, "a person's address is not for applying"
    assert email("<p>Our founder is Ann Lee</p>", careers=True) is None
    assert email("<p>jobs@other.com privacy@acme.com accommodations@acme.com to apply</p>", careers=True) is None
    assert owner("www.jobs.acme.co.uk") == "acme.co.uk" and owner("jobs.acme.com") == "acme.com"


def test_careers_links() -> None:
    def found(*links: tuple[str, str]) -> str | None:
        return careers_link("".join(f'<a class="x" href="{u}"><span>{t}</span></a>' for u, t in links), "https://www.acme.com/")

    for text in ("Careers", "Careers 12", "Jobs at Acme", "Careers &mdash; We&#39;re hiring!", "Join our team", "Open roles"):
        assert found(("/team", "Team"), ("/x", text)) == "https://www.acme.com/x", text
    assert found(("/carriers/join", "For carriers"), ("/career-guide/", "Career guide"), ("/learn/career-paths", "Career paths"), ("/", "Jobs"), ("https://other.com/careers", "Careers"), ("https://[bad", "Jobs")) is None
    assert found(("/career-guide/", "Career guide"), ("http://careers.acme.com", "Life here")) == "https://careers.acme.com"
    assert found(("https://jobs.ashbyhq.com/acme", "See more")) == "https://jobs.ashbyhq.com/acme"


def test_boards_and_fields() -> None:
    assert find_board('<script src="https://boards.greenhouse.io/embed/job_board/js?for=acme"></script>') == BoardLink("greenhouse", "acme")
    assert find_board("https://jobs.lever.co/a https://jobs.lever.co/b") is None, "several companies: not this one's board"
    for link in (BoardLink("greenhouse", "a"), BoardLink("lever", "a", "eu"), BoardLink("lever", "a"), BoardLink("ashby", "a"), BoardLink("workable", "a")):
        assert board_from_url(link.url) == link
    assert [infer_field(x) for x in ("delivery robots", "cloud storage", "software for drones", "coffee", None)] == ["hardware", "software", "both", "unknown", "unknown"]


def add(database: Database, **websites: str) -> None:
    with database.session() as s:
        YcRepository(s).save([{"name": n, "website": w} for n, w in websites.items()], "own_list", own=True)


def test_websites(database: Database) -> None:
    seed(database)
    with database.session() as s:
        s.execute(delete(YcCompany))
    add(database, good="https://good.com", bought="https://bought.com", shy="https://shy.com", down="https://down.com")
    web = Web({
        "https://good.com/": '<a href="/about">About</a><a href="/careers">Careers</a>',
        "https://good.com/careers": 'Write to careers@good.com or see <a href="https://jobs.lever.co/goodco">open roles</a>',
        "https://api.lever.co/v0/postings/goodco?mode=json": [{"id": "x", "text": "Dev", "hostedUrl": "https://jobs.lever.co/goodco/x", "categories": {}}],
        "https://bought.com/": httpx.Response(301, headers={"location": "https://giant.com/"}), "https://giant.com/": "info@giant.com info@bought.com",
        "https://shy.com/robots.txt": "User-agent: *\nDisallow: /", "https://shy.com/": "jobs@shy.com",
        "https://down.com/": httpx.Response(500),
    })
    yc = YcService(database, client=web.client, sleep=no_wait, is_public=is_public)
    assert asyncio.run(yc.check_sites()) == "4 websites checked: 1 careers pages, 1 email addresses, 1 with a job board we can read"
    found = rows(database)
    good = found["good"]
    assert (good.careers_url, good.email, good.email_kind, good.email_page, good.company_id) == ("https://good.com/careers", "careers@good.com", "jobs", "https://good.com/careers", "good")
    assert found["bought"].email is None and "giant.com" in found["bought"].site_note
    assert found["shy"].email is None and "robots.txt" in found["shy"].site_note and "https://shy.com/" not in web.asked
    assert found["down"].site_checked_at and "500" in found["down"].site_note
    web.asked.clear()
    assert asyncio.run(yc.check_sites()) == "no website needs a check" and web.asked == []

    web.pages["https://good.com/"] = httpx.Response(500)
    asyncio.run(yc.check_sites(company_id="good"))
    assert rows(database)["good"].email == "careers@good.com", "a site that is down loses nothing"


def test_an_unchanged_board_is_not_downloaded_again(database: Database) -> None:
    seed(database)
    with database.session() as s:
        for b in s.scalars(select(CompanyBoard).where(CompanyBoard.token != "meesho")):
            s.delete(b)
    marks: list[str | None] = []
    changed = False

    def answer(request: httpx.Request) -> httpx.Response:
        marks.append(request.headers.get("if-none-match"))
        if marks[-1] == '"v1"' and not changed:
            return httpx.Response(304)
        jobs = [{"id": i, "text": "Dev", "hostedUrl": f"https://jobs.lever.co/meesho/{i}", "categories": {}} for i in (["b"] if changed else ["a", "b"])]
        return httpx.Response(200, json=jobs, headers={"etag": '"v2"' if changed else '"v1"'})

    c = Collector(database, client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)), sleep=no_wait)
    go = lambda: asyncio.run(c.collect(["lever"], max_age=ALL))  # noqa: E731
    assert (go().added, marks) == (2, [None])
    with database.session() as s:
        s.get(Job, "lever-meesho-a").status = "unknown"
    r = go()
    assert (r.read, r.unchanged, r.found, r.added, r.closed, marks[-1]) == (1, 1, 2, 0, 0, '"v1"')
    with database.session() as s:
        assert s.get(Job, "lever-meesho-a").status == "open"
        s.scalar(select(CompanyBoard)).answer_mark = '0.0.1|"v1"'
    assert go().unchanged == 0 and marks[-1] is None, "a new version reads everything once"
    changed = True
    r = go()
    assert (r.unchanged, r.closed, marks[-1]) == (0, 1, '"v1"')


def test_planned_moments() -> None:
    at = lambda *x: datetime(*x).astimezone()  # noqa: E731
    six = time(6)  # 26 December 2026 is a Saturday
    assert last_slot(at(2026, 12, 26, 12), ["mon", "thu"], six) == at(2026, 12, 24, 6)
    assert last_slot(at(2026, 12, 24, 5), ["mon", "thu"], six) == at(2026, 12, 21, 6)
    assert last_slot(at(2026, 12, 24, 5), ["thu"], six) == at(2026, 12, 17, 6)
    assert last_slot(at(2026, 12, 24, 5), [], six) is None
    assert Settings(update_days="Monday, thu").update_days == ["mon", "thu"] and len(Settings(update_days="daily").update_days) == 7 and Settings().update_days == []
    with pytest.raises(ValidationError):
        Settings(update_days="someday")


def test_updates_run_once_for_each_planned_day(database: Database) -> None:
    calls = []

    async def good() -> str:
        calls.append("good")
        return "fine"

    async def bad() -> str:
        calls.append("bad")
        raise RuntimeError("no internet")

    u = Updater(database, Settings(update_days="daily", update_time="00:00"), {"bad": bad, "good": good})
    assert u.due() == ["bad", "good"]
    assert asyncio.run(u.run()) == {"bad": "failed: no internet", "good": "fine"} and calls == ["bad", "good"]
    assert u.due() == [], "the failed one waits an hour"
    now = datetime.now().astimezone()
    assert u.due(now + timedelta(days=1, minutes=1)) == ["bad", "good"]
    with database.session() as s:
        s.get(UpdateTask, "bad").last_tried_at = utcnow() - timedelta(hours=2)
    assert u.due() == ["bad"]


def test_searching_uses_only_the_database(client: TestClient) -> None:
    with client.app.state.database.session() as s:
        s.execute(delete(YcCompany))
        YcRepository(s).save([{"name": "Zeta", "niche": "cloud bookkeeping", "category": "Fintech", "field": "software", "field_method": "inferred", "funded_year": 2020, "batch": "Winter 2020",
                               "email": "jobs@zeta.com", "email_kind": "jobs"}, {"name": "Rover", "field": "both", "stage": "Seed", "closed_year": 2022}], "own_list")
    names = lambda **p: [c["name"] for c in client.get("/api/v1/yc-companies", params=p).json()["items"]]  # noqa: E731
    assert names() == ["Rover", "Zeta"]
    assert names(q="BOOKKEEPING zeta") == names(category="fintech") == names(has_email=True) == names(year=2020) == names(active=True) == names(batch="winter") == ["Zeta"]
    assert names(field="hardware") == names(stage="seed") == ["Rover"] and names(field="software") == ["Rover", "Zeta"] and names(q="%") == []
    assert client.get("/api/v1/yc-companies/zeta").json()["email"] == "jobs@zeta.com"
    assert client.get("/api/v1/yc-companies/nobody").status_code == 404
    updates = client.get("/api/v1/updates").json()
    assert updates["days"] == [] and [t["key"] for t in updates["tasks"]] == ["yc_companies", "yc_websites", "jobs"] and not any(t["due"] for t in updates["tasks"])
