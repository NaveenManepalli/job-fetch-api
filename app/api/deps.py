import secrets
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.core.errors import ApiError

_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Needed only when the service was started with JOBFETCH_API_KEY")


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.database.session() as session:
        yield session


def require_key(request: Request, sent: Annotated[str | None, Security(_header)] = None) -> None:
    wanted = request.app.state.settings.api_key
    if wanted and not secrets.compare_digest((sent or "").encode(), wanted.get_secret_value().encode()):
        raise ApiError(401, "unauthorized", "Send the right key in the X-API-Key header")


SessionDep = Annotated[Session, Depends(get_session)]
