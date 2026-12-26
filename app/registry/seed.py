"""Fills an empty registry with the known sources and the starting list of companies. Safe to repeat."""

import json
from pathlib import Path

from app.storage.database import Database
from app.storage.repositories.companies import CompanyRepository
from app.storage.repositories.sources import SourceRepository
from app.storage.repositories.yc import YcRepository

DATA = Path(__file__).resolve().parents[1] / "data"


def seed(database: Database) -> int:
    """Returns how many company boards were added."""
    sources = json.loads((DATA / "sources.json").read_text(encoding="utf-8"))
    companies = json.loads((DATA / "companies.json").read_text(encoding="utf-8"))
    with database.session() as session:
        repository = SourceRepository(session)
        for source in sources:
            repository.save_definition(source)
        session.flush()
        yc = YcRepository(session)
        if not yc.revisions():
            # From Wikidata (CC0), read on 26 December 2026. Later updates come from there too.
            yc.save(json.loads((DATA / "yc_companies.json").read_text(encoding="utf-8")), "wikidata")
        registry = CompanyRepository(session)
        return sum(
            registry.add_board(name=c["name"], source_key=c["board"], token=c["slug"], found_through="starting_list", evidence="On the starting list. Not yet read by this service",
                               careers_url=f"https://{c['slug']}" if c["board"] == "career_pages" else None)[1]
            for c in companies
        )
