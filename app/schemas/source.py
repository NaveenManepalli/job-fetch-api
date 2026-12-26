from datetime import datetime
from typing import Literal

from app.schemas.common import Schema

State = Literal["not_built", "off", "never_run", "ok", "failing", "paused"]


class SourceOut(Schema):
    key: str
    label: str
    priority: int
    kind: str
    access: str
    access_note: str | None
    enabled: bool
    built: bool


class SourceHealth(Schema):
    key: str
    state: State
    last_success_at: datetime | None
    last_failure_at: datetime | None
    last_error: str | None
    consecutive_failures: int
    paused_until: datetime | None
