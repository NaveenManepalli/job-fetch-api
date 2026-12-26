"""What every connector gets and gives back."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from urllib.parse import urlsplit

from app.core.http import Fetcher


@dataclass(frozen=True)
class Board:
    id: int
    company: str
    source: str
    token: str
    region: str = "global"


@dataclass
class RawJob:
    """A job as the source gave it, in one shape for all sources. `description` is None when it was not read this time."""

    key: str
    title: str
    url: str
    locations: list[str] = field(default_factory=list)
    country: str | None = None
    work_mode: str = "unknown"
    salary: str | None = None
    team: str | None = None
    employment_type: str | None = None
    posted_at: datetime | None = None
    updated_at: datetime | None = None
    valid_through: date | None = None
    description: str | None = None


@dataclass
class Known:
    """What is already saved for a board: job key -> when the source last changed it. Skipped: pages that hold no job.
    Mark: what the source called its last answer (its ETag), to ask "has this changed?" instead of for everything."""

    jobs: dict[str, datetime | None] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)
    mark: str | None = None


@dataclass
class Listing:
    """`jobs` were read now. `listed` are all keys the source shows now, also those not read again. A saved job that is not listed has closed."""

    jobs: list[RawJob]
    listed: set[str]
    skipped: dict[str, str] = field(default_factory=dict)  # key -> why there is no job on that page
    waiting: int = 0  # found, but left for the next run


class Connector(ABC):
    key: str

    @abstractmethod
    async def fetch(self, board: Board, http: Fetcher, known: Known) -> Listing: ...


def when(value: object) -> datetime | None:
    """ISO text or milliseconds, always with a time zone."""
    try:
        if isinstance(value, bool) or value in (None, ""):
            return None
        if isinstance(value, int | float):
            return datetime.fromtimestamp(value / 1000, UTC)
        found = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return found if found.tzinfo else found.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def good(job: RawJob) -> bool:
    """A job needs an id, a title and a safe link. Anything else may be missing."""
    return bool(job.key and job.title.strip()) and urlsplit(job.url).scheme == "https"


def listing(jobs: list[RawJob]) -> Listing:
    usable = [j for j in jobs if good(j)]
    return Listing(usable, {j.key for j in usable})


def rows(value: object) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        from app.core.http import FetchError

        raise FetchError("the answer did not have the expected shape")
    return value
