"""Builds the web app."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import __version__
from app.api.deps import require_key
from app.api.routes import companies, health, jobs, sources, yc
from app.core.config import Settings, get_settings
from app.core.errors import add_error_handlers
from app.core.logging import setup_logging
from app.registry.seed import seed
from app.scheduler import Updater
from app.storage.database import Database

log = logging.getLogger("jobfetch")
API = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging(settings.log_level)
        database = Database(settings.database_url.get_secret_value())
        await run_in_threadpool(database.migrate)
        added = await run_in_threadpool(seed, database)
        app.state.database, app.state.started = database, time.monotonic()
        log.info("started", extra={"version": __version__, "database_kind": database.url.get_backend_name(), "boards_added": added})
        app.state.updater = Updater(database, settings)
        updates = asyncio.create_task(app.state.updater.forever()) if settings.update_days else None
        yield
        if updates:
            updates.cancel()
            with suppress(asyncio.CancelledError):
                await updates
        database.close()
        log.info("stopped")

    app = FastAPI(title="Job Fetch API", version=__version__, lifespan=lifespan, description="Collects job posts from permitted sources and serves them. Answers come from its own database, never from a live search.")
    app.state.settings = settings
    add_error_handlers(app)

    @app.middleware("http")
    async def _log(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        log.info("request", extra={"method": request.method, "path": request.url.path, "status": response.status_code, "ms": round((time.perf_counter() - start) * 1000, 1)})
        return response

    # A website open in the same browser can't reach this service by pointing its own name at this computer.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.include_router(health.router, prefix=API)
    for module in (jobs, companies, sources, yc):
        app.include_router(module.router, prefix=API, dependencies=[Depends(require_key)])
    return app
