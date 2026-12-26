import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.core.config import Settings
from app.main import create_app
from app.storage.database import Database
from app.storage.models import Job, JobDescription, JobSource


@pytest.fixture(autouse=True)
def _own_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never read the developer's .env file."""
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("JOBFETCH_UPDATE_DAYS", "off")  # and never start an update by themselves


@pytest.fixture
def url(tmp_path: Path) -> str:
    """SQLite, or the empty test database in JOBFETCH_TEST_URL. Everything in that database is deleted."""
    other = os.environ.get("JOBFETCH_TEST_URL")
    if not other:
        return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    engine = create_engine(other)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    engine.dispose()
    return other


@pytest.fixture
def database(url: str) -> Iterator[Database]:
    db = Database(url)
    db.migrate()
    yield db
    db.close()


@pytest.fixture
def client(url: str) -> Iterator[TestClient]:
    with TestClient(create_app(Settings(database_url=url)), base_url="http://localhost") as c:
        yield c


def make_job(n: int, company_id: str = "adyen", **more: object) -> Job:
    values = dict(
        id=f"greenhouse-adyen-{n}", company_id=company_id, title=f"Engineer {n}", normalized_title=f"engineer {n}", dedupe_key=str(n), locations=["Bengaluru"],
        apply_url=f"https://example.com/{n}", posted_at=datetime(2026, 1, n, tzinfo=UTC), description=JobDescription(body="Build things", hash="x"),
        sources=[JobSource(source_key="greenhouse", external_id=f"adyen-{n}", url=f"https://example.com/{n}")],
    )
    return Job(**(values | more))
