import os
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import make_job
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, StatementError

from app.registry.seed import seed
from app.storage.database import Database
from app.storage.models import Base, Company, CompanyBoard, Job, JobSource, Source
from app.storage.repositories.companies import CompanyRepository
from app.storage.repositories.jobs import JobRepository

BOARDS = 113


def test_migrations_build_exactly_the_tables_in_the_models(database: Database) -> None:
    with database.engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
    database.migrate()  # a second time changes nothing
    assert database.revision() == "0003"


def test_seeding_twice_adds_nothing_and_keeps_the_switches(database: Database) -> None:
    assert seed(database) == BOARDS
    with database.session() as s:
        s.get(Source, "greenhouse").enabled = False
    assert seed(database) == 0
    with database.session() as s:
        assert s.get(Source, "greenhouse").enabled is False
        assert s.scalar(select(func.count()).select_from(CompanyBoard)) == BOARDS
        # Nothing has been read yet, so nothing may claim to be verified.
        assert s.scalar(select(func.count()).select_from(Company).where(Company.status != "candidate")) == 0


def test_two_boards_of_one_company_become_one_company(database: Database) -> None:
    seed(database)
    with database.session() as s:
        repo = CompanyRepository(s)
        first, added = repo.add_board(name="Zeta Labs Pvt Ltd", source_key="lever", token="zeta-labs-test", found_through="test", evidence="x")
        second, _ = repo.add_board(name="Zeta Labs", source_key="ashby", token="zeta-labs-test", found_through="test", evidence="x")
        again, twice = repo.add_board(name="Other name", source_key="lever", token="zeta-labs-test", found_through="test", evidence="x")
        assert (added, twice) == (True, False) and first.id == second.id == again.id == "zeta-labs-pvt-ltd"
        assert len(first.boards) == 2


def test_jobs_are_saved_read_back_and_protected(database: Database) -> None:
    seed(database)
    ist = timezone(timedelta(hours=5, minutes=30))
    with database.session() as s:
        s.add(make_job(1, posted_at=datetime(2026, 1, 1, 5, 30, tzinfo=ist)))
        s.add(make_job(2, status="closed"))
    with database.session() as s:
        repo = JobRepository(s)
        assert repo.get("greenhouse-adyen-1").posted_at == datetime(2026, 1, 1, tzinfo=UTC)
        assert [j.id for j in repo.for_company("adyen")[0]] == ["greenhouse-adyen-1"]
        assert repo.for_company("adyen", status=None)[1] == 2 and repo.count_open() == 1
    for bad in (make_job(3, company_id="nobody"), make_job(3, status="maybe"), make_job(3, experience_min=5, experience_max=2),
                make_job(3, sources=[JobSource(source_key="greenhouse", external_id="adyen-1", url="x")])):
        with pytest.raises(IntegrityError), database.session() as s:
            s.add(bad)
    with pytest.raises(StatementError, match="time zone"), database.session() as s:
        s.add(make_job(3, posted_at=datetime(2026, 1, 1)))
    with database.session() as s:
        assert s.scalar(select(func.count()).select_from(Job)) == 2, "a failed save leaves nothing behind"


@pytest.mark.skipif("JOBFETCH_TEST_URL" in os.environ, reason="this command is for SQLite")
def test_backup_is_a_working_copy(database: Database, tmp_path: Path) -> None:
    seed(database)
    copy = Database(f"sqlite:///{database.backup(tmp_path / 'b' / 'copy.db').as_posix()}")
    with copy.session() as s:
        assert s.scalar(select(func.count()).select_from(CompanyBoard)) == BOARDS
    copy.close()
    with pytest.raises(FileExistsError):
        database.backup(tmp_path / "b" / "copy.db")
