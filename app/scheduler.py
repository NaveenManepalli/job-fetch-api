"""Updates the database on chosen days. Searching never waits for this and never uses the internet.

Every update first asks whether anything changed, and downloads only what did.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, time, timedelta

from app.acquisition.manager import FRESH, Collector
from app.core.config import DAYS, Settings
from app.storage.database import Database
from app.storage.models import UpdateTask, utcnow
from app.yc.service import YcService

log = logging.getLogger("jobfetch.updates")
LOOK_EVERY = 300
TRY_AGAIN = timedelta(hours=1)


def last_slot(now: datetime, days: list[str], at: time) -> datetime | None:
    """The latest planned moment that has passed, in this computer's time. None when updates are off."""
    for back in range(8):
        day = now.date() - timedelta(days=back)
        moment = datetime.combine(day, at).astimezone()
        if DAYS[day.weekday()] in days and moment <= now:
            return moment
    return None


class Updater:
    def __init__(self, database: Database, settings: Settings, tasks: dict[str, Callable[[], Awaitable[str]]] | None = None) -> None:
        self.database, self.settings = database, settings
        yc = YcService(database, contact=settings.contact)
        self.tasks = tasks or {"yc_companies": yc.update_list, "yc_websites": yc.check_sites, "jobs": self._jobs}

    async def _jobs(self) -> str:
        r = await Collector(self.database).collect(max_age=FRESH)
        return f"{r.read} boards read, {r.unchanged} of them unchanged: {r.added} new jobs, {r.closed} closed, {len(r.failed)} boards failed"

    def due(self, now: datetime | None = None) -> list[str]:
        """Tasks not done since the last planned moment. A missed day is caught up once; a failure waits an hour."""
        now = now or datetime.now().astimezone()
        slot = last_slot(now, self.settings.update_days, self.settings.update_time)
        if slot is None:
            return []
        with self.database.session() as session:
            known = {t.key: t for t in session.query(UpdateTask)}
        waiting = []
        for key in self.tasks:
            t = known.get(key)
            if t and ((t.last_done_at and t.last_done_at >= slot) or (t.last_error and t.last_tried_at and now - t.last_tried_at < TRY_AGAIN)):
                continue
            waiting.append(key)
        return waiting

    async def run(self, keys: list[str] | None = None) -> dict[str, str]:
        results = {}
        for key in self.due() if keys is None else keys:
            tried, error = utcnow(), None
            try:
                results[key] = await self.tasks[key]()
            except Exception as e:  # noqa: BLE001 - one update never stops the next
                log.error("an update failed", exc_info=e, extra={"task": key})
                error = str(e)[:500] or type(e).__name__
                results[key] = f"failed: {error}"
            await asyncio.to_thread(self._note, key, tried, None if error else results[key], error)
            log.info("update", extra={"task": key, "result": results[key]})
        return results

    def _note(self, key: str, tried: datetime, result: str | None, error: str | None) -> None:
        with self.database.session() as session:
            row = session.get(UpdateTask, key) or UpdateTask(key=key)
            row.last_tried_at, row.last_error = tried, error
            if error is None:
                row.last_done_at, row.last_result = utcnow(), result
            session.add(row)

    async def forever(self) -> None:
        while True:
            try:
                await self.run(await asyncio.to_thread(self.due))
            except Exception as e:  # noqa: BLE001 - the database may be busy; the next look tries again
                log.error("could not look for updates", exc_info=e)
            await asyncio.sleep(LOOK_EVERY)
