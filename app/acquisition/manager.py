"""Runs the connectors. Sources work side by side, and a failing one never stops the others."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

import httpx

from app.acquisition import CONNECTORS
from app.acquisition.connectors.base import Board, Connector
from app.core.endpoints import PROVIDERS
from app.core.http import FetchError, Fetcher, Refused, Unchanged, new_client, public_address
from app.storage.database import Database
from app.storage.models import Source, utcnow
from app.storage.repositories.collecting import CollectingRepository, EmptyAnswer

log = logging.getLogger("jobfetch.collect")
FRESH = timedelta(hours=6)
SITES_AT_ONCE = 4


@dataclass
class Report:
    read: int = 0
    unchanged: int = 0  # of the boards read: nothing new, so nothing was downloaded
    found: int = 0
    added: int = 0
    closed: int = 0
    waiting: int = 0
    failed: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # source -> why it was not asked


class Collector:
    def __init__(self, database: Database, *, connectors: dict[str, Connector] | None = None, client: Callable[[], httpx.AsyncClient] = new_client, **fetcher_options: object) -> None:
        self.database, self.connectors, self._client = database, connectors or CONNECTORS, client
        self._options = {"is_public": public_address} | fetcher_options

    async def collect(self, sources: list[str] | None = None, *, company_id: str | None = None, max_age: timedelta = FRESH) -> Report:
        """Reads every board older than max_age. Boards keep their saved jobs when they can't be read."""
        report = Report()
        self._saving = asyncio.Lock()  # SQLite takes one writer at a time
        wanted = await asyncio.to_thread(self._sources, sources, report)
        async with self._client() as client:
            await asyncio.gather(*(self._source(key, client, company_id, max_age, report) for key in wanted))
        async with self._saving:
            await asyncio.to_thread(self._tidy)
        return report

    def _sources(self, only: list[str] | None, report: Report) -> list[str]:
        with self.database.session() as session:
            found = []
            for source in session.query(Source).order_by(Source.priority, Source.key):
                if source.key not in self.connectors or (only and source.key not in only):
                    continue
                if not source.enabled:
                    report.skipped[source.key] = "switched off"
                elif source.paused_until and source.paused_until > utcnow():
                    report.skipped[source.key] = f"paused until {source.paused_until:%Y-%m-%d %H:%M} UTC, because it refused requests"
                else:
                    found.append(source.key)
            return found

    async def _source(self, key: str, client: httpx.AsyncClient, company_id: str | None, max_age: timedelta, report: Report) -> None:
        boards = await asyncio.to_thread(self._due, key, max_age, company_id)
        manners, own_sites = PROVIDERS[key], key == "career_pages"
        shared = Fetcher(client, manners, **(self._options | {"is_public": None}))
        refused = asyncio.Event()
        slots = asyncio.Semaphore(SITES_AT_ONCE if own_sites else manners.parallel)

        async def one(board: Board) -> None:
            async with slots:
                if refused.is_set():
                    return
                # Each company's own site gets its own pace, and is checked to be a public address.
                http = Fetcher(client, manners, **self._options) if own_sites else shared
                await self._board(board, http, report, refused, whole_source=not own_sites)

        await asyncio.gather(*(one(b) for b in boards))
        if refused.is_set():
            report.skipped[key] = "stopped early, because it refused requests"

    def _due(self, key: str, max_age: timedelta, company_id: str | None) -> list[Board]:
        with self.database.session() as session:
            return CollectingRepository(session).due(key, max_age, company_id)

    async def _board(self, board: Board, http: Fetcher, report: Report, refused: asyncio.Event, *, whole_source: bool) -> None:
        run_id, known = await self._write(lambda r: r.start(board))
        try:
            try:
                listing = await self.connectors[board.source].fetch(board, http, known)
                result = await self._write(lambda r: r.save(run_id, board, listing, known.mark))
            except Unchanged:
                result = await self._write(lambda r: r.unchanged(run_id, board))
        except asyncio.CancelledError:
            await asyncio.shield(self._write(lambda r: r.abandon(run_id)))
            raise
        except Exception as e:  # noqa: BLE001 - whatever went wrong with one board stays with that board
            if not isinstance(e, FetchError | EmptyAnswer):
                log.error("a connector failed", exc_info=e, extra={"source": board.source, "board": board.token})
            if isinstance(e, Refused) and whole_source:
                refused.set()
            shown = e if isinstance(e, FetchError | EmptyAnswer) else FetchError(f"unexpected answer ({type(e).__name__})")
            await self._write(lambda r: r.fail(run_id, board, shown, whole_source=whole_source))
            report.failed.append(f"{board.company} ({board.source}): {shown}")
            return
        report.read += 1
        for name, count in result.items():
            setattr(report, name, getattr(report, name) + count)
        log.info("board read", extra={"source": board.source, "board": board.token, **result})

    async def _write(self, work: Callable[[CollectingRepository], object]):  # noqa: ANN202
        def run() -> object:
            with self.database.session() as session:
                return work(CollectingRepository(session))

        async with self._saving:
            return await asyncio.to_thread(run)

    def _tidy(self) -> None:
        with self.database.session() as session:
            CollectingRepository(session).tidy()
