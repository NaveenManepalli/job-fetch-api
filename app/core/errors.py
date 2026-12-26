"""Every error has the same shape: {"error": {"code", "message", "details"}}."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, ProgrammingError
from starlette.exceptions import HTTPException

log = logging.getLogger("jobfetch")
CODES = {400: "bad_request", 401: "unauthorized", 404: "not_found", 405: "method_not_allowed", 409: "conflict", 429: "too_many_requests"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def error_response(status: int, code: str, message: str, details: list | None = None, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "details": details or []}}, status, headers)


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, e: ApiError) -> JSONResponse:
        return error_response(e.status, e.code, e.message)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException) -> JSONResponse:
        return error_response(e.status_code, CODES.get(e.status_code, "error"), str(e.detail), headers=e.headers)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        # The value that was sent is left out, so nothing private is echoed or logged.
        details = [{"field": ".".join(str(p) for p in x["loc"][1:]), "message": x["msg"]} for x in e.errors()]
        return error_response(422, "invalid_request", "Some values are not valid", details)

    @app.exception_handler(OperationalError)
    @app.exception_handler(ProgrammingError)
    async def _database(_: Request, e: Exception) -> JSONResponse:
        log.error("database unavailable", exc_info=e)
        return error_response(503, "database_unavailable", "The database can't be reached right now", headers={"Retry-After": "10"})

    @app.exception_handler(Exception)
    async def _other(_: Request, e: Exception) -> JSONResponse:
        log.error("unexpected error", exc_info=e)
        return error_response(500, "internal_error", "Something went wrong. The service log has the details")
