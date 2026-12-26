import asyncio
import gzip
import json
from datetime import UTC, date, datetime

import httpx
import pytest
from web import Web, is_public

from app.acquisition import CONNECTORS
from app.acquisition.connectors.base import Board, Known, Listing
from app.acquisition.connectors.career_pages import page_key, read_job
from app.core.http import FetchError, NotFound, Refused, public_address

GH = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"


def read(source: str, web: Web, known: Known | None = None, token: str = "acme", region: str = "global") -> Listing:
    return asyncio.run(CONNECTORS[source].fetch(Board(1, "Acme", source, token, region), web.fetcher(is_public=is_public if source == "career_pages" else None), known or Known()))


def gh(n: int, **more: object) -> dict:
    return {"id": n, "title": f" Engineer {n} ", "location": {"name": "Bengaluru; Remote - India"}, "absolute_url": f"https://boards.greenhouse.io/acme/jobs/{n}",
            "first_published": "2026-01-05T05:30:00+05:30", "updated_at": "2026-02-01T00:00:00Z", **more}


def test_greenhouse_reads_descriptions_only_when_something_changed() -> None:
    web = Web({GH: {"jobs": [gh(1), gh(2)]}, f"{GH}/1": {"content": "&lt;p&gt;Java &amp;amp; Spring&lt;/p&gt;&lt;ul&gt;&lt;li&gt;AWS&lt;/li&gt;&lt;/ul&gt;"}, f"{GH}/2": {"content": ""}})
    found = read("greenhouse", web)
    job = found.jobs[0]
    assert (job.key, job.locations, job.country, job.work_mode, job.posted_at) == ("1", ["Bengaluru", "Remote - India"], "IN", "remote", datetime(2026, 1, 5, tzinfo=UTC))
    assert job.description == "Java & Spring\n\n- AWS"
    web.asked.clear()
    same = read("greenhouse", web, Known({"1": datetime(2026, 2, 1, tzinfo=UTC), "2": datetime(2026, 1, 1, tzinfo=UTC)}))
    assert web.asked == [GH, f"{GH}/2"] and same.jobs[0].description is None and same.listed == {"1", "2"}


def test_greenhouse_uses_one_big_answer_for_many_jobs_and_survives_a_job_that_just_closed() -> None:
    many = [gh(n) for n in range(1, 21)]
    web = Web({GH: {"jobs": many}, f"{GH}?content=true": {"jobs": [{**j, "content": "text"} for j in many]}})
    assert all(j.description == "text" for j in read("greenhouse", web).jobs) and len(web.asked) == 2
    web = Web({GH: {"jobs": [gh(1), gh(2)]}, f"{GH}/1": {"content": "x"}})
    assert read("greenhouse", web).listed == {"1"}


def test_lever() -> None:
    row = {"id": "x", "text": "Backend Developer", "categories": {"location": "Pune", "allLocations": ["Pune", "Bengaluru"], "team": "Core", "commitment": "Full-time"}, "country": "IN", "workplaceType": "hybrid",
           "createdAt": 1767225600000, "hostedUrl": "https://jobs.lever.co/acme/x", "descriptionPlain": "Java", "lists": [{"text": "You have", "content": "<li>2+ years</li>"}], "salaryRange": {"min": 10, "max": 20, "currency": "INR"}}
    web = Web({"https://api.eu.lever.co/v0/postings/acme?mode=json": [row, {**row, "id": "y", "hostedUrl": "javascript:alert(1)"}, {**row, "id": "z", "text": ""}]})
    (job,) = read("lever", web, region="eu").jobs
    assert (job.locations, job.country, job.work_mode, job.salary, job.team, job.employment_type) == (["Pune", "Bengaluru"], "IN", "hybrid", "10 – 20 INR", "Core", "Full-time")
    assert job.posted_at == datetime(2026, 1, 1, tzinfo=UTC) and job.description == "Java\n\nYou have\n- 2+ years"


def test_ashby_leaves_out_hidden_jobs() -> None:
    row = {"id": "r", "title": "Engineer", "location": "Remote", "isRemote": True, "publishedAt": "2026-01-02", "jobUrl": "https://jobs.ashbyhq.com/acme/r", "descriptionHtml": "<p>Go</p>", "compensation": {"compensationTierSummary": "$1"}}
    rows = [row, {**row, "id": "h", "isListed": False}, {**row, "id": "o", "location": "Chennai", "workplaceType": "OnSite", "isRemote": True, "address": {"postalAddress": {"addressCountry": "India"}}}]
    found = read("ashby", Web({"https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true": {"jobs": rows}}))
    assert [(j.key, j.work_mode, j.country, j.description, j.salary) for j in found.jobs] == [("r", "remote", None, "Go", "$1"), ("o", "onsite", "IN", "Go", "$1")]


def test_workable_joins_the_cities_of_one_job() -> None:
    row = {"title": "Dev", "shortcode": "AB", "url": "https://apply.workable.com/j/AB", "telecommuting": False, "department": "", "employment_type": "Full-time", "published_on": "2026-05-29", "description": "<p>Hi</p>"}
    places = [{"countryCode": "IN", "country": "India", "city": "Pune", "region": "Maharashtra"}, {"country": "Secret", "hidden": True}]
    web = Web({"https://www.workable.com/api/accounts/acme?details=true": {"jobs": [{**row, "locations": places}, {**row, "city": "Berlin", "country": "Germany"}]}})
    (job,) = read("workable", web).jobs
    assert (job.locations, job.country, job.work_mode, job.team, job.description) == (["Pune, Maharashtra, India", "Berlin, Germany"], "IN", "unknown", None, "Hi")


@pytest.mark.parametrize(("source", "url"), [("greenhouse", GH), ("lever", "https://api.lever.co/v0/postings/acme?mode=json"), ("workable", "https://www.workable.com/api/accounts/acme?details=true"),
                                              ("ashby", "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true")])
def test_a_changed_answer_is_an_error_and_never_no_jobs(source: str, url: str) -> None:
    for wrong in ({"jobs": None}, {"jobs": ["x"]}, "<html>"):
        with pytest.raises((FetchError, AttributeError)):
            read(source, Web({url: wrong}))
    with pytest.raises(NotFound):
        read(source, Web())


# ---- Career pages ----
POSTING = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Java Developer &amp; Lead", "description": "&lt;p&gt;Build&lt;/p&gt;", "datePosted": "2026-12-01", "validThrough": "2027-01-31T00:00:00Z", "employmentType": ["FULL_TIME", "CONTRACTOR"],
           "jobLocation": [{"@type": "Place", "address": {"addressLocality": "Pune", "addressCountry": {"@type": "Country", "name": "India"}}}], "baseSalary": {"currency": "INR", "value": {"minValue": 5, "maxValue": 9, "unitText": "YEAR"}}}


def page(*blocks: object) -> str:
    return "<html>" + "".join(f'<script nonce="a" type="application/ld+json">{b if isinstance(b, str) else json.dumps(b)}</script>' for b in blocks) + "</html>"


def urls(*paths: str) -> str:
    return "<urlset>" + "".join(f"<url><loc>{p if p.startswith('http') else 'https://careers.acme.com' + p}</loc></url>" for p in paths) + "</urlset>"


def test_structured_data_in_its_many_shapes() -> None:
    job = read_job("k", "https://a.com/job/1", page("{broken", {"@graph": [{"@type": "Organization"}, POSTING]}))
    assert (job.title, job.description, job.locations, job.country, job.salary, job.employment_type, job.valid_through) == ("Java Developer & Lead", "Build", ["Pune, India"], "IN", "5 – 9 INR per year", "FULL_TIME, CONTRACTOR", date(2027, 1, 31))
    far = read_job("k", "https://a.com/job/1", page({"@type": ["JobPosting"], "title": "X", "jobLocationType": "TELECOMMUTE", "applicantLocationRequirements": {"@type": "Country", "name": "India"}, "jobLocation": None}))
    assert (far.work_mode, far.locations, far.country) == ("remote", ["India"], "IN")
    assert read_job("k", "u", page([POSTING, POSTING])) is None, "a list of jobs is not one job"
    assert read_job("k", "u", "<html>Java Developer, Pune</html>") is None, "nothing is guessed from the looks of a page"


def test_career_pages_follow_robots_and_read_a_limited_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(CONNECTORS["career_pages"], "pages_per_run", 2)
    site = "https://careers.acme.com"
    web = Web({
        f"{site}/robots.txt": f"User-agent: *\nDisallow: /job/private\nSitemap: {site}/sitemap.xml\nSitemap: https://other.com/sitemap.xml",
        f"{site}/sitemap.xml": urls("/sitemap-jobs.xml.gz", "/sitemap-blog.xml"),
        f"{site}/sitemap-jobs.xml.gz": gzip.compress(urls("/job/1/tokyo", "/job/2/pune-dev", "/pt-br/job/2/pune-dev", "/job/3/bengaluru", "/job/private/4", "https://evil.com/job/5", "/about/6").encode()),
        f"{site}/job/2/pune-dev": page(POSTING), f"{site}/job/3/bengaluru": page({"@type": "WebPage"}),
    })
    found = read("career_pages", web, token="careers.acme.com")
    assert [j.url for j in found.jobs] == [f"{site}/job/2/pune-dev"] and list(found.skipped) == [page_key("/job/3/bengaluru")] and found.waiting == 1
    assert found.listed == {page_key("/job/1/tokyo"), page_key("/job/2/pune-dev")}
    assert not any("private" in u or "evil" in u or "other.com" in u or "blog" in u for u in web.asked)
    web.asked.clear()
    again = read("career_pages", web, Known({found.jobs[0].key: None}, set(found.skipped)), "careers.acme.com")
    assert [u for u in web.asked if "/job/" in u] == [f"{site}/job/1/tokyo"] and page_key("/job/1/tokyo") not in again.listed, "that page is gone"


def test_career_pages_that_forbid_everything_or_are_too_slow() -> None:
    site = "https://careers.acme.com"
    for rules in ("User-agent: *\nDisallow: /", "User-agent: *\nCrawl-delay: 60"):
        web = Web({f"{site}/robots.txt": rules, f"{site}/sitemap.xml": urls("/job/1/x"), f"{site}/job/1/x": page(POSTING)})
        with pytest.raises(FetchError):
            read("career_pages", web, token="careers.acme.com")
        assert not any("/job/" in u for u in web.asked)


# ---- The way requests are made ----
def test_retries_only_what_can_get_better() -> None:
    url, slept = "https://a.com/x", []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    web = Web({url: [httpx.Response(503), httpx.ConnectError("x"), httpx.Response(200, json=1)]})
    assert asyncio.run(web.fetcher(sleep=sleep).json(url)) == 1 and len(web.asked) == 3 and slept[1] > slept[0] >= 1
    web = Web({url: httpx.Response(500)})
    with pytest.raises(FetchError, match="HTTP 500"):
        asyncio.run(web.fetcher().get(url))
    assert len(web.asked) == 3
    for status in (400, 401, 403, 429):
        web = Web({url: httpx.Response(status, headers={"Retry-After": "7200"})})
        with pytest.raises(FetchError) as e:
            asyncio.run(web.fetcher().get(url))
        assert len(web.asked) == 1 and isinstance(e.value, Refused) == (status != 400)
        assert status == 400 or e.value.wait == 7200


def test_requests_are_spaced_out() -> None:
    slept = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    async def go() -> None:
        http = Web({"https://a.com/x": "1"}).fetcher(sleep=sleep)
        http.pause = 1
        await asyncio.gather(*(http.get("https://a.com/x") for _ in range(3)))

    asyncio.run(go())
    assert [round(s) for s in slept] == [1, 2]


def test_a_site_cannot_lead_us_to_this_computer() -> None:
    async def outside(host: str) -> bool:
        return host == "good.com"

    for target in ("https://127.0.0.1/x", "http://good.com/x", "https://inside.local/x"):
        web = Web({"https://good.com/a": httpx.Response(302, headers={"location": target}), target: "secret"})
        with pytest.raises(FetchError, match="public"):
            asyncio.run(web.fetcher(is_public=outside).get("https://good.com/a"))
        assert target not in web.asked
    assert not asyncio.run(public_address("127.0.0.1")) and not asyncio.run(public_address("localhost")) and not asyncio.run(public_address("10.0.0.1"))
