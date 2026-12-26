"""Collecting jobs from sources."""

from app.acquisition.connectors.ashby import Ashby
from app.acquisition.connectors.base import Connector
from app.acquisition.connectors.career_pages import CareerPages
from app.acquisition.connectors.greenhouse import Greenhouse
from app.acquisition.connectors.lever import Lever
from app.acquisition.connectors.workable import Workable

CONNECTORS: dict[str, Connector] = {c.key: c for c in (Greenhouse(), Ashby(), Lever(), Workable(), CareerPages())}
# Sources this version can really read. A source that is only planned is not listed.
BUILT: frozenset[str] = frozenset(CONNECTORS)
