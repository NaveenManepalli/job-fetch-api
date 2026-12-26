"""Jobs on a company's own website, read from the structured data (schema.org JobPosting) that companies publish for search engines.

Only pages that robots.txt allows are read, slowly, and only a limited number each time. Nothing is guessed from a page's looks.
"""

import gzip
import hashlib
import html
import json
import re
import zlib
from datetime import date
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from app.acquisition.connectors.base import Board, Connector, Known, Listing, RawJob, good, when
from app.classification.location import country, work_mode
from app.core.http import USER_AGENT, FetchError, Fetcher, NotFound
from app.core.text import html_to_text, unique

_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]\s]+)", re.I)
_JOB_PATH = re.compile(r"/jobs?/(?=.*\d)", re.I)
_LANGUAGE = re.compile(r"^/(?:[a-z]{2}(?:[-_][a-z]{2,4})?/|global/|us/){1,2}", re.I)
_SCRIPT = re.compile(r"<script[^>]*type\s*=\s*[\"']?application/ld\+json[\"']?[^>]*>(.*?)</script>", re.I | re.S)
MAX_SITEMAPS = 8
MAX_PAUSE = 10


class CareerPages(Connector):
    key = "career_pages"
    pages_per_run = 40

    async def fetch(self, board: Board, http: Fetcher, known: Known) -> Listing:
        host = board.token
        robots = await self._robots(host, http)
        pages = await self._job_pages(host, robots, http)
        if not pages:
            raise FetchError("no job pages were found in the site's sitemap")
        fresh = [k for k in pages if k not in known.jobs and k not in known.skipped]
        # Pages whose address names a place we know come first.
        fresh.sort(key=lambda k: country([re.sub(r"[^a-zA-Z]+", " ", pages[k])]) is None)
        jobs, skipped, gone = [], {}, set()
        for key in fresh[: self.pages_per_run]:
            try:
                job = read_job(key, pages[key], (await http.get(pages[key])).decode("utf-8", "replace"))
            except NotFound:
                gone.add(key)
                continue
            if job and good(job):
                jobs.append(job)
            else:
                skipped[key] = "no usable job data on this page"
        if not known.jobs and not jobs:
            raise FetchError("the job pages hold no structured job data")
        return Listing(jobs, set(pages) - gone - set(skipped) - known.skipped, skipped, waiting=max(0, len(fresh) - self.pages_per_run))

    @staticmethod
    async def _robots(host: str, http: Fetcher) -> RobotFileParser:
        robots = RobotFileParser()
        try:
            robots.parse((await http.get(f"https://{host}/robots.txt")).decode("utf-8", "replace").lstrip("\ufeff").splitlines())
        except NotFound:
            robots.parse([])  # no rules means no limits
        wanted = robots.crawl_delay(USER_AGENT)
        if wanted and float(wanted) > MAX_PAUSE:
            raise FetchError(f"the site asks for {wanted} seconds between requests, which is too slow to be useful")
        http.pause = max(http.pause, float(wanted or 0))
        return robots

    async def _job_pages(self, host: str, robots: RobotFileParser, http: Fetcher) -> dict[str, str]:
        todo = [u for u in robots.site_maps() or [f"https://{host}/sitemap.xml"] if same_site(u, host)]
        pages: dict[str, str] = {}
        for done in range(MAX_SITEMAPS):
            if done >= len(todo):
                break
            found = [html.unescape(u) for u in _LOC.findall(_unpack(await http.get(todo[done])))]
            maps = [u for u in found if re.search(r"\.xml(\.gz)?($|\?)", u, re.I) and same_site(u, host)]
            # When a site has a sitemap just for jobs, the others are not needed.
            todo += [u for u in ([m for m in maps if "job" in urlsplit(m).path.lower()] or maps) if u not in todo]
            for url in found:
                path = urlsplit(url).path
                if not _JOB_PATH.search(path) or not same_site(url, host) or not robots.can_fetch(USER_AGENT, url):
                    continue
                key = page_key(path)
                if key not in pages or _english(url) > _english(pages[key]):
                    pages[key] = url
        return pages


def _unpack(body: bytes) -> str:
    if body[:2] == b"\x1f\x8b":
        try:
            unpacker = zlib.decompressobj(16 + zlib.MAX_WBITS)
            body = unpacker.decompress(body, 60_000_000)  # a small file can unpack to an endless one
        except (zlib.error, gzip.BadGzipFile) as e:
            raise FetchError("the sitemap could not be unpacked") from e
    return body.decode("utf-8", "replace")


def same_site(url: str, host: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and (parts.hostname or "").removeprefix("www.") == host.removeprefix("www.")


def _english(url: str) -> int:
    path = urlsplit(url).path.lower()
    return 2 if re.match(r"/(us/en|en|en[-_][a-z]{2}|global/en|in/en)/", path) else 1 if not _LANGUAGE.match(path) else 0


def page_key(path: str) -> str:
    """The same job in another language has the same key."""
    return hashlib.sha256(_LANGUAGE.sub("/", path).rstrip("/").lower().encode()).hexdigest()[:16]


def _postings(value: object, depth: int = 0) -> list[dict]:
    if depth > 6:
        return []
    if isinstance(value, list):
        return [p for v in value for p in _postings(v, depth + 1)]
    if not isinstance(value, dict):
        return []
    kind = value.get("@type")
    if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
        return [value]
    return [p for v in value.values() if isinstance(v, dict | list) for p in _postings(v, depth + 1)]


def _text(value: object) -> str | None:
    """schema.org lets most values be a text, a named thing or a list of them."""
    if isinstance(value, dict):
        value = value.get("name") or value.get("value")
    if isinstance(value, list):
        return ", ".join(unique(*(_text(v) for v in value))) or None
    return html.unescape(str(value)).strip() or None if isinstance(value, str | int | float) else None


def _salary(value: object) -> str | None:
    if not isinstance(value, dict):
        return None
    amount = value.get("value")
    amount = amount if isinstance(amount, dict) else {"value": amount}
    numbers = " – ".join(unique(*(str(amount[k]) for k in ("minValue", "maxValue") if amount.get(k)))) or _text(amount.get("value"))
    unit = str(amount.get("unitText") or "").lower()
    return " ".join(unique(numbers, _text(value.get("currency")), f"per {unit}" if unit else None))[:255] if numbers and numbers != "0" else None


def read_job(key: str, url: str, page: str) -> RawJob | None:
    for block in _SCRIPT.findall(page):
        try:
            found = _postings(json.loads(block.strip(), strict=False))
        except (ValueError, RecursionError):
            continue
        if len(found) == 1:  # a page with several postings is a list, not a job
            return _raw(key, url, found[0])
    return None


def _raw(key: str, url: str, p: dict) -> RawJob:
    places = p.get("jobLocation") or []
    addresses = [a for x in (places if isinstance(places, list) else [places]) if isinstance(x, dict) and isinstance(a := x.get("address") or {}, dict)]
    locations = unique(*(", ".join(unique(_text(a.get("addressLocality")), _text(a.get("addressRegion")), _text(a.get("addressCountry")))) for a in addresses))
    remote = "TELECOMMUTE" in (_text(p.get("jobLocationType")) or "").upper()
    if remote and not locations:
        locations = unique(_text(p.get("applicantLocationRequirements")))
    description = str(p.get("description") or "")
    until = when(p.get("validThrough"))
    valid: date | None = until.date() if until else None
    return RawJob(
        key=key, title=_text(p.get("title")) or "", url=url, locations=locations, country=country(locations, _text(addresses[0].get("addressCountry")) if addresses else None),
        work_mode=work_mode(locations, remote=remote), salary=_salary(p.get("baseSalary")), team=_text(p.get("occupationalCategory")), employment_type=_text(p.get("employmentType")),
        posted_at=when(p.get("datePosted")), valid_through=valid,
        # Many sites escape their HTML twice.
        description=html_to_text(html.unescape(description) if "&lt;" in description else description),
    )
