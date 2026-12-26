"""Opens the database and brings its tables up to date."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, create_engine, event, make_url
from sqlalchemy.orm import Session, sessionmaker

MIGRATIONS = Path(__file__).parent / "migrations"


class Database:
    """One engine and its sessions. Work happens in short sessions, so web requests and collectors don't block each other."""

    def __init__(self, url: str) -> None:
        self.url = make_url(url)
        self.is_sqlite = self.url.get_backend_name() == "sqlite"
        if self.is_sqlite and self.url.database not in (None, "", ":memory:"):
            Path(self.url.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine: Engine = create_engine(self.url, pool_pre_ping=True)
        if self.is_sqlite:
            event.listen(self.engine, "connect", _sqlite_setup)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Saves when the block ends well, and undoes everything when it fails."""
        with self._sessions.begin() as session:
            yield session

    def migrate(self) -> None:
        with self.engine.begin() as connection:
            command.upgrade(_alembic(connection), "head")

    def revision(self) -> str | None:
        with self.engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()

    def backup(self, to: Path) -> Path:
        """A complete copy of a SQLite database, safe while the service runs. PostgreSQL has pg_dump for this."""
        if not self.is_sqlite:
            raise RuntimeError("this command is for SQLite. For PostgreSQL use pg_dump")
        to.parent.mkdir(parents=True, exist_ok=True)
        if to.exists():
            raise FileExistsError(f"{to} already exists")
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("VACUUM INTO ?", (str(to),))
        return to

    def close(self) -> None:
        self.engine.dispose()


def _alembic(connection) -> Config:  # noqa: ANN001
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    config.attributes["connection"] = connection
    return config


def _sqlite_setup(connection, _record) -> None:  # noqa: ANN001
    cursor = connection.cursor()
    for pragma in ("foreign_keys = ON", "journal_mode = WAL", "synchronous = NORMAL", "busy_timeout = 5000"):
        cursor.execute(f"PRAGMA {pragma}")
    cursor.close()
