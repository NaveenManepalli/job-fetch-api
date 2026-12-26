from fastapi import APIRouter

from app.acquisition import BUILT
from app.api.deps import SessionDep
from app.api.mapping import source_health, source_out
from app.schemas.source import SourceHealth, SourceOut
from app.storage.repositories.sources import SourceRepository

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("")
def list_sources(session: SessionDep) -> list[SourceOut]:
    """Every source, highest priority first. `built` is false while this version can't read it yet."""
    return [source_out(s, BUILT) for s in SourceRepository(session).all()]


@router.get("/health")
def sources_health(session: SessionDep) -> list[SourceHealth]:
    return [source_health(s, BUILT) for s in SourceRepository(session).all()]
