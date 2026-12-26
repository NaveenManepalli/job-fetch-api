"""One careful way to ask the internet: spaced out, limited in size and time, and quick to stop when a site says no."""

import asyncio
import ipaddress
import json
import logging
import random
import socket
from collections.abc import Awaitable, Callable
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlsplit

import httpx

from app import __version__
from app.core.endpoints import Provider
from app.storage.models import utcnow

if TYPE_CHECKING:
    from app.acquisition.connectors.base import Known

log = logging.getLogger("jobfetch.http")
USER_AGENT = f"job-fetch-api/{__version__}"
MAX_BYTES = 60_000_000


class FetchError(Exception):
    """The request did not work. `status` is the HTTP status, when there was an answer."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class NotFound(FetchError):
    pass


class Unchanged(Exception):  # noqa: N818 - not an error
    """The site says its answer is the same as the one we already saved, and sent nothing."""


class Refused(FetchError):
    """401, 403 or 429: the site does not want this now. Never retried; `wait` is how long to stay away, in seconds."""

    def __init__(self, message: str, status: int, wait: float) -> None:
        super().__init__(message, status)
        self.wait = wait


def _wait(response: httpx.Response) -> float:
    raw = response.headers.get("retry-after", "")
    try:
        seconds = float(raw) if raw.replace(".", "", 1).isdigit() else (parsedate_to_datetime(raw) - utcnow()).total_seconds()
    except (TypeError, ValueError):
        seconds = 0
    return min(max(seconds, 3600), 7 * 86_400)


async def public_address(host: str) -> bool:
    """False for this computer and the local network, whatever the name looks like."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as e:
        raise FetchError("the site's name could not be found") from e
    return bool(found) and all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found)


class Fetcher:
    """Shared by everything that talks to one provider, so its limits count for all of it."""

    def __init__(self, client: httpx.AsyncClient, manners: Provider, *, retries: int = 2, is_public: Callable[[str], Awaitable[bool]] | None = None, contact: str | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._client, self._retries, self._is_public, self._sleep = client, retries, is_public, sleep
        self._slots, self._turn = asyncio.Semaphore(manners.parallel), asyncio.Lock()
        self.pause, self._next = manners.pause, 0.0
        self._agent = f"{USER_AGENT} ({contact})" if contact else USER_AGENT

    async def json(self, url: str, known: "Known | None" = None) -> object:
        """With `known`, first asks whether anything changed since known.mark. Raises Unchanged when not."""
        try:
            _, body, mark = await self._get(url, known.mark if known else None)
            answer = json.loads(body)
            if known:
                known.mark = mark
            return answer
        except ValueError as e:
            raise FetchError("the answer was not valid JSON") from e

    async def get(self, url: str) -> bytes:
        return (await self._get(url))[1]

    async def page(self, url: str) -> tuple[str, bytes]:
        """Also says where the page was found in the end, after redirects."""
        return (await self._get(url))[:2]

    async def _get(self, url: str, mark: str | None = None) -> tuple[str, bytes, str | None]:
        async with self._slots:
            for attempt in range(self._retries + 1):
                try:
                    return await self._once(url, mark)
                except (NotFound, Refused):
                    raise
                except FetchError as e:
                    if attempt == self._retries or (e.status is not None and e.status < 500):
                        raise
                    await self._sleep(2**attempt + random.random())
        raise AssertionError("unreachable")

    async def _take_turn(self) -> None:
        async with self._turn:
            now = asyncio.get_running_loop().time()
            if self._next > now:
                await self._sleep(self._next - now)
            self._next = max(now, self._next) + self.pause

    async def _once(self, url: str, mark: str | None) -> tuple[str, bytes, str | None]:
        headers = {"User-Agent": self._agent} | ({"If-None-Match": mark} if mark else {})
        for _ in range(5):
            if self._is_public:
                parts = urlsplit(url)
                if parts.scheme != "https" or not parts.hostname or not await self._is_public(parts.hostname):
                    raise FetchError("only public https pages can be read", 400)
            await self._take_turn()
            try:
                async with self._client.stream("GET", url, headers=headers) as response:
                    if response.is_redirect and "location" in response.headers:
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code == 304 and mark:
                        raise Unchanged
                    self._check(response)
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise FetchError("the answer was too large", 400)
                    return url, bytes(body), response.headers.get("etag")
            except httpx.TimeoutException as e:
                raise FetchError("timed out") from e
            except httpx.HTTPError as e:
                raise FetchError("could not be reached") from e
        raise FetchError("too many redirects", 400)

    @staticmethod
    def _check(response: httpx.Response) -> None:
        status = response.status_code
        if status in (401, 403, 429):
            raise Refused(f"the site refused the request (HTTP {status})", status, _wait(response))
        if status in (404, 410):
            raise NotFound(f"not found (HTTP {status})", status)
        if status != 200:
            raise FetchError(f"HTTP {status}", status)


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10), follow_redirects=False)
