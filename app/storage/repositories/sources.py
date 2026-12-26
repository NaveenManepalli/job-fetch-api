from sqlalchemy import select
from sqlalchemy.orm import Session

from app.storage.models import Source


class SourceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def all(self) -> list[Source]:
        return list(self.session.scalars(select(Source).order_by(Source.priority, Source.label)))

    def save_definition(self, definition: dict) -> None:
        """Adds a source or updates its description. The on/off switch of a known source stays as it was set."""
        known = self.session.get(Source, definition["key"])
        if known is None:
            self.session.add(Source(**definition))
            return
        for field in ("label", "priority", "kind", "access", "access_note"):
            setattr(known, field, definition[field])
