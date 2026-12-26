"""Adds one company from a link, after reading its board to see that it really has jobs."""

from urllib.parse import urlsplit

import httpx

from app.acquisition import CONNECTORS
from app.acquisition.connectors.base import Board, Known
from app.core.endpoints import PROVIDERS
from app.core.http import FetchError, Fetcher, public_address
from app.registry.links import BoardLink, board_from_url
from app.storage.database import Database
from app.storage.repositories.companies import CompanyRepository


async def register(database: Database, client: httpx.AsyncClient, url: str, name: str, *, found_through: str = "added_by_hand", **fetcher_options: object) -> tuple[str, int, bool]:
    """Returns the company's id, how many jobs it lists now, and whether it was new. Nothing is saved when the check fails."""
    link = board_from_url(url)
    if link is None:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise FetchError("that is not an https link")
        link = BoardLink("career_pages", parts.hostname.lower())
    board = Board(0, name, link.source, link.token, link.region)
    connector = CONNECTORS[link.source]
    if link.source == "career_pages":
        connector = type(connector)()
        connector.pages_per_run = 3
    listing = await connector.fetch(board, Fetcher(client, PROVIDERS[link.source], **({"is_public": public_address} | fetcher_options)), Known())
    if not listing.listed:
        raise FetchError("that board shows no jobs now, so it can't be checked")
    with database.session() as session:
        company, added = CompanyRepository(session).add_board(
            name=name, source_key=link.source, token=link.token, region=link.region, found_through=found_through,
            evidence=f"Checked when it was added: {len(listing.listed)} jobs listed", careers_url=f"https://{link.token}" if link.source == "career_pages" else None)
        return company.id, len(listing.listed), added
