"""Which hiring system a link belongs to. Uses the address only, so it never needs the internet."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

_TOKEN = re.compile(r"[\w.-]{1,120}")


@dataclass(frozen=True)
class BoardLink:
    source: str
    token: str
    region: str = "global"

    @property
    def url(self) -> str:
        """The address board_from_url turns back into this."""
        eu = ".eu" if self.region == "eu" else ""
        return {"greenhouse": "https://boards.greenhouse.io/", "lever": f"https://jobs{eu}.lever.co/", "ashby": "https://jobs.ashbyhq.com/", "workable": "https://apply.workable.com/"}[self.source] + self.token


def board_from_url(url: str) -> BoardLink | None:
    """None when the link is not a known hiring system. It may still be a company's own career page."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    path = [unquote(p) for p in parts.path.split("/") if p]
    first = path[0] if path else ""
    link = None
    if re.fullmatch(r"(job-)?boards(\.eu)?\.greenhouse\.io", host):
        link = BoardLink("greenhouse", parse_qs(parts.query).get("for", [""])[0] if first == "embed" else first)
    elif host in ("jobs.lever.co", "jobs.eu.lever.co"):
        link = BoardLink("lever", first, "eu" if ".eu." in host else "global")
    elif host == "jobs.ashbyhq.com":
        link = BoardLink("ashby", first)
    elif host == "apply.workable.com":
        link = BoardLink("workable", "" if first in ("j", "api") else first)
    elif host.endswith(".workable.com") and host.count(".") == 2 and not host.startswith("www."):
        link = BoardLink("workable", host.split(".")[0])
    return link if link and _TOKEN.fullmatch(link.token) else None
