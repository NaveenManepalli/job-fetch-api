"""A pretend internet for tests. Anything not listed answers 404, so no test can reach a real site."""

import httpx

from app.core.endpoints import Provider
from app.core.http import Fetcher


class Web:
    def __init__(self, pages: dict[str, object] | None = None) -> None:
        self.pages, self.asked = pages or {}, []

    def answer(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append(url)
        page = self.pages.get(url)
        if isinstance(page, list) and page and isinstance(page[0], httpx.Response | Exception):
            page = page.pop(0) if len(page) > 1 else page[0]
        if isinstance(page, Exception):
            raise page
        if page is None:
            return httpx.Response(404)
        if isinstance(page, httpx.Response):
            return httpx.Response(page.status_code, headers=page.headers, content=page.content)
        return httpx.Response(200, **({"content": page} if isinstance(page, str | bytes) else {"json": page}))

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.answer))

    def fetcher(self, **options: object) -> Fetcher:
        return Fetcher(self.client(), Provider(parallel=2, pause=0), **({"sleep": no_wait} | options))


async def no_wait(_: float) -> None:
    return None


async def is_public(_: str) -> bool:
    return True
