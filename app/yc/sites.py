"""Looks on a company's own website for its careers page and the address it published for applicants.

At most a handful of pages for each site, only those that robots.txt allows. An address is never put together from a name.
"""

import html
import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit

from app.acquisition.connectors.career_pages import CareerPages
from app.core.http import USER_AGENT, FetchError, Fetcher, NotFound
from app.core.text import html_to_text
from app.registry.links import BoardLink, board_from_url
from app.yc.fields import NOT_FOR_JOBS

_ANCHOR = re.compile(r"<a\b[^>]*?\bhref\s*=\s*[\"']([^\"'<>]+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
_URL = re.compile(r"https?://[^\s\"'<>\\)]+", re.I)
_CALLED = r"(?:careers?|jobs?|join us|join (?:our|the) team|work (?:with|at|for) us|open (?:positions|roles)|we.?re hiring|hiring)"
# "Careers", "Jobs at Acme" and "Careers - We're hiring!" are careers pages. "Career guide" and "Job search" are something else.
_CAREERS_TEXT = re.compile(rf"\W*{_CALLED}(?:\s+(?:at|@)\s.{{1,40}}|[\W\d]*(?:(?:we.?re )?hiring)?[\W\d]*)", re.I)
_CAREERS_PATH = re.compile(r"/(?:careers?|jobs?|join-us|join-our-team|work-with-us|work-at-[\w-]+|open-positions|open-roles|hiring)(?:\.html?)?/?$", re.I)
_CAREERS_HOST = re.compile(r"^(?:careers?|jobs)\.", re.I)
_CAREERS_TITLE = re.compile(rf"\b{_CALLED}\b", re.I)
_CONTACT = re.compile(r"\bcontact([- ]us)?\b", re.I)
_EMAIL = re.compile(r"(?<![\w.+-])([a-z0-9][\w.+-]{0,63})@((?:[a-z0-9-]+\.)+[a-z]{2,24})\b", re.I)
_FOR_JOBS = re.compile(r"(careers?|jobs?|hiring|recruit\w*|talent|join(-?us)?|apply|applications?|work|hr|people|cv|resumes?)([+._-].*)?", re.I)
_GENERAL = re.compile(r"(hello|hi|hey|contact|info|team|founders?)", re.I)
_ASKS = re.compile(r"\b(apply|resum[eé]|cv|send us|email us|e-mail us|write to|get in touch)\b", re.I)


@dataclass
class SiteAnswer:
    careers_url: str | None = None
    board: BoardLink | None = None
    email: str | None = None
    email_kind: str | None = None
    email_page: str | None = None
    note: str | None = None


def owner(host: str) -> str:
    """The part of a host name a company owns: jobs.acme.com and www.acme.com are both acme.com."""
    parts = host.lower().split(".")
    return ".".join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "ac") else parts[-2:])


def _readable(raw: bytes) -> str:
    return re.sub(r"<!--.*?-->", " ", raw.decode("utf-8", "replace"), flags=re.S)


def find_email(page: str, site: str, *, careers: bool) -> tuple[str, str] | None:
    """The best published address and its kind. A person's own address counts only where the careers page asks to write to it."""
    links = " ".join(f" {unquote(html.unescape(href[7:])).split('?')[0]} " for href, _ in _ANCHOR.findall(page) if href.lower().startswith("mailto:"))
    # An address inside a link is often shown as "Apply" or "Email us": keep both next to each other.
    shown = html_to_text(_ANCHOR.sub(lambda m: f" {m[2]} {unquote(m[1][7:]).split('?')[0]} " if m[1].lower().startswith("mailto:") else m[0], page))
    general = asked = None
    for text in (links, shown):
        for m in _EMAIL.finditer(text):
            name, address = m[1], m[0].lower()
            if owner(m[2]) != site or NOT_FOR_JOBS.search(name):
                continue
            if _FOR_JOBS.fullmatch(name):
                return address, "jobs"
            if careers and not asked and text is shown and _ASKS.search(text[max(0, m.start() - 120) : m.end() + 60]):
                asked = address
            if not general and _GENERAL.fullmatch(name):
                general = address
    return (asked, "jobs") if asked else (general, "contact") if general else None


def find_board(page: str) -> BoardLink | None:
    """The hiring system a page uses. Links to several companies' boards say nothing about this one."""
    found = Counter(b for u in _URL.findall(html.unescape(page.replace("\\/", "/"))) if (b := board_from_url(u)) and b.token.lower() not in ("embed", "api", "assets", "static"))
    return next(iter(found)) if len(found) == 1 else None


def _links(page: str, base: str) -> list[tuple[str, str]]:
    """The page's links to the company itself or to a hiring system, with their texts."""
    found = []
    for href, text in _ANCHOR.findall(page):
        try:
            url = urljoin(base, html.unescape(href.strip())).split("#")[0]
            host = urlsplit(url).hostname
        except ValueError:
            continue
        if host and url.startswith("http") and (owner(host) == owner(urlsplit(base).hostname or "") or board_from_url(url)):
            found.append((re.sub(r"^http:", "https:", url), " ".join(html_to_text(text).split())))
    return found


def careers_link(page: str, base: str) -> str | None:
    links = [(u, t) for u, t in _links(page, base) if u.rstrip("/") != base.rstrip("/")]
    return next((u for u, t in links if _CAREERS_TEXT.fullmatch(t)), None) or next(
        (u for u, _ in links if _CAREERS_PATH.search(urlsplit(u).path) or _CAREERS_HOST.search(urlsplit(u).hostname or "") or board_from_url(u)), None)


class SiteReader:
    def __init__(self, http: Fetcher) -> None:
        self._http, self._robots = http, {}

    async def _page(self, url: str) -> tuple[str, str]:
        host = urlsplit(url).hostname or ""
        if host not in self._robots:
            self._robots[host] = await CareerPages._robots(host, self._http)
        if not self._robots[host].can_fetch(USER_AGENT, url):
            raise FetchError("robots.txt does not allow it")
        found, body = await self._http.page(url)
        return found, _readable(body)

    async def read(self, website: str) -> SiteAnswer:
        parts = urlsplit(website if "//" in website else f"https://{website}")
        if not parts.hostname:
            raise FetchError("the website's address is not usable")
        site, answer = owner(parts.hostname), SiteAnswer()
        home_url, home = await self._page(f"https://{parts.netloc}{parts.path or '/'}")
        now = urlsplit(home_url).hostname or ""
        if owner(now) != site:
            # Often a company that was bought. That address belongs to someone else.
            answer.note = f"the website now leads to {now}"
            return answer
        careers = careers_link(home, home_url)
        pages = [(home_url, home, False)]
        if careers:
            answer.careers_url, answer.board = careers, board_from_url(careers)
        if answer.board is None:
            try:
                url, page = await self._page(careers or urljoin(home_url, "/careers"))
                title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
                # Without a link to it, a page counts only when it calls itself a careers page.
                if careers or (title and _CAREERS_TITLE.search(title[1]) and owner(urlsplit(url).hostname or "") == site):
                    answer.careers_url = careers or url
                    answer.board = board_from_url(url) or find_board(page)
                    pages.insert(0, (url, page, True))
            except NotFound:
                if careers:
                    answer.careers_url = None
            except FetchError as e:
                answer.note = f"careers page: {e}"
        self._email(answer, pages, site)
        if answer.email is None and (contact := next((u for u, t in _links(home, home_url) if len(t) < 40 and _CONTACT.search(t) and not board_from_url(u)), None)):
            try:
                url, page = await self._page(contact)
                self._email(answer, [(url, page, False)], site)
            except FetchError:
                pass
        return answer

    @staticmethod
    def _email(answer: SiteAnswer, pages: list[tuple[str, str, bool]], site: str) -> None:
        for url, page, careers in pages:
            found = find_email(page, site, careers=careers)
            if found and (answer.email is None or (found[1] == "jobs" and answer.email_kind != "jobs")):
                answer.email, answer.email_kind, answer.email_page = *found, url
