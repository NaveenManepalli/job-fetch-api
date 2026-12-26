"""The tables Job Fetch owns: companies, their job boards, sources, jobs, and the history of collecting them.

Nothing here is about a user. Applications, resumes and approvals belong to whoever uses this service.
"""

from datetime import UTC, date, datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, MetaData, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """SQLite forgets time zones. Times always go in as UTC and always come out as UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("a time without a time zone can't be saved")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:  # noqa: ANN001
        return value if value is None else (value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC))


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_name)s", "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s", "pk": "pk_%(table_name)s",
    })
    type_annotation_map = {datetime: UtcDateTime, str: String(255)}


def one_of(column: str, *values: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=column)


class Source(Base):
    """A place jobs come from, with its priority and how it is doing."""

    __tablename__ = "sources"
    __table_args__ = (one_of("access", "public_api", "public_feed", "public_page", "unchecked", "not_permitted"),)
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    label: Mapped[str]
    priority: Mapped[int]  # 1 is the highest
    kind: Mapped[str] = mapped_column(String(20))  # company_board, career_page or job_board
    access: Mapped[str] = mapped_column(String(20))
    access_note: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_success_at: Mapped[datetime | None]
    last_failure_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(default=0)
    paused_until: Mapped[datetime | None]  # set after a 403 or 429, so the source is left alone


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (one_of("status", "candidate", "verified", "unavailable"),)
    id: Mapped[str] = mapped_column(String(120), primary_key=True)  # readable, e.g. "acme-labs"
    name: Mapped[str]
    normalized_name: Mapped[str] = mapped_column(index=True)
    domain: Mapped[str | None] = mapped_column(unique=True)
    careers_url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="candidate")
    found_through: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    boards: Mapped[list["CompanyBoard"]] = relationship(back_populates="company", cascade="all, delete-orphan", order_by="CompanyBoard.id")


class CompanyBoard(Base):
    """A company's page in a hiring system: the provider and the company's name there."""

    __tablename__ = "company_boards"
    __table_args__ = (UniqueConstraint("source_key", "region", "token"), one_of("status", "unverified", "active", "unavailable"))
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    source_key: Mapped[str] = mapped_column(ForeignKey("sources.key"))
    token: Mapped[str]
    region: Mapped[str] = mapped_column(String(10), default="global")
    status: Mapped[str] = mapped_column(String(20), default="unverified")
    evidence: Mapped[str | None] = mapped_column(Text)  # how we know this board belongs to the company
    verified_at: Mapped[datetime | None]
    last_checked_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(default=0)
    empty_answers: Mapped[int] = mapped_column(default=0, server_default="0")  # in a row, while jobs were open
    paused_until: Mapped[datetime | None]
    answer_mark: Mapped[str | None]  # what the source called its last answer, to ask whether it changed
    company: Mapped[Company] = relationship(back_populates="boards")


class YcCompany(Base):
    """A company funded by Y Combinator. Empty means not known: nothing in this table is guessed."""

    __tablename__ = "yc_companies"
    __table_args__ = (one_of("field", "software", "hardware", "both", "unknown"), one_of("field_method", "stated", "inferred", "unknown"),
                      one_of("email_kind", "jobs", "contact", "given"))
    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    name: Mapped[str]
    normalized_name: Mapped[str] = mapped_column(index=True)
    website: Mapped[str | None] = mapped_column(Text)
    batch: Mapped[str | None] = mapped_column(String(40))  # the YC program, e.g. "Winter 2013"
    funded_year: Mapped[int | None] = mapped_column(index=True)
    closed_year: Mapped[int | None]
    stage: Mapped[str | None] = mapped_column(String(40))  # pre-seed, seed, series a...
    niche: Mapped[str | None] = mapped_column(Text)  # what it does, in a few words
    category: Mapped[str | None]
    field: Mapped[str] = mapped_column(String(10), default="unknown")
    field_method: Mapped[str] = mapped_column(String(10), default="unknown")
    email: Mapped[str | None]
    email_kind: Mapped[str | None] = mapped_column(String(10))
    email_page: Mapped[str | None] = mapped_column(Text)  # where the company published it
    careers_url: Mapped[str | None] = mapped_column(Text)
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"))  # set when its jobs are collected too
    source: Mapped[str] = mapped_column(String(20))
    source_ref: Mapped[str | None] = mapped_column(String(40), unique=True)
    source_revision: Mapped[str | None] = mapped_column(String(40))
    own_values: Mapped[list[str]] = mapped_column(JSON, default=list)  # columns the user filled in; updates leave them alone
    site_checked_at: Mapped[datetime | None]
    site_note: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class UpdateTask(Base):
    """When each scheduled update last ran, so a day that was missed is caught up and a finished one is not repeated."""

    __tablename__ = "update_tasks"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_tried_at: Mapped[datetime | None]
    last_done_at: Mapped[datetime | None]
    last_result: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)


class Job(Base):
    """One opening. The same opening found in several places is one row here, with several job_sources."""

    __tablename__ = "jobs"
    __table_args__ = (
        one_of("status", "open", "closed", "unknown"),
        one_of("work_mode", "remote", "hybrid", "onsite", "unknown"),
        one_of("experience_method", "stated", "inferred", "unknown"),
        CheckConstraint("experience_max IS NULL OR experience_min IS NULL OR experience_max >= experience_min", name="experience_range"),
        CheckConstraint("experience_confidence BETWEEN 0 AND 1", name="experience_confidence"),
        Index("ix_jobs_status_posted", "status", "posted_at"),
        Index("ix_jobs_status_role", "status", "role_family"),
    )
    id: Mapped[str] = mapped_column(String(400), primary_key=True)  # "greenhouse-acme-123", as in the Node.js version
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    normalized_title: Mapped[str] = mapped_column(String(500))
    dedupe_key: Mapped[str] = mapped_column(String(64), index=True)
    role_family: Mapped[str | None] = mapped_column(String(60))
    team: Mapped[str | None]
    locations: Mapped[list[str]] = mapped_column(JSON, default=list)
    country: Mapped[str | None] = mapped_column(String(80), index=True)
    work_mode: Mapped[str] = mapped_column(String(10), default="unknown")
    employment_type: Mapped[str | None] = mapped_column(String(40))
    salary: Mapped[str | None]
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    experience_min: Mapped[float | None] = mapped_column(Float)
    experience_max: Mapped[float | None] = mapped_column(Float)
    experience_category: Mapped[str] = mapped_column(String(20), default="unknown")
    experience_method: Mapped[str] = mapped_column(String(10), default="unknown")
    experience_evidence: Mapped[str | None] = mapped_column(Text)
    experience_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    apply_url: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="open")
    posted_at: Mapped[datetime | None]
    valid_through: Mapped[date | None] = mapped_column(Date)
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_verified_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    company: Mapped[Company] = relationship()
    description: Mapped["JobDescription | None"] = relationship(back_populates="job", cascade="all, delete-orphan")
    sources: Mapped[list["JobSource"]] = relationship(back_populates="job", cascade="all, delete-orphan", order_by="JobSource.id")


class JobDescription(Base):
    """Kept apart from jobs, because it is long and lists don't need it."""

    __tablename__ = "job_descriptions"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    body: Mapped[str] = mapped_column(Text)
    hash: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(default=utcnow)
    job: Mapped[Job] = relationship(back_populates="description")


class JobSource(Base):
    """Where a job was seen. Keeps the original link of every place."""

    __tablename__ = "job_sources"
    __table_args__ = (UniqueConstraint("source_key", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    source_key: Mapped[str] = mapped_column(ForeignKey("sources.key"))
    board_id: Mapped[int | None] = mapped_column(ForeignKey("company_boards.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(400))
    url: Mapped[str] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    source_updated_at: Mapped[datetime | None]  # the version whose description is saved
    job: Mapped[Job] = relationship(back_populates="sources")


class SkippedPage(Base):
    """A career page without usable job data, so it is not read again every time."""

    __tablename__ = "skipped_pages"
    board_id: Mapped[int] = mapped_column(ForeignKey("company_boards.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    reason: Mapped[str]
    seen_at: Mapped[datetime] = mapped_column(default=utcnow)


class JobVerification(Base):
    __tablename__ = "job_verifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    status: Mapped[str] = mapped_column(String(10))
    detail: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(default=utcnow)
    job: Mapped[Job] = relationship()


class DedupeRecord(Base):
    """Why two posts were counted as one opening, so a wrong merge can be understood and undone."""

    __tablename__ = "dedupe_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    duplicate_external_id: Mapped[str] = mapped_column(String(400))
    source_key: Mapped[str] = mapped_column(ForeignKey("sources.key"))
    reason: Mapped[str] = mapped_column(Text)
    score: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AcquisitionRun(Base):
    __tablename__ = "acquisition_runs"
    __table_args__ = (one_of("status", "running", "ok", "failed", "interrupted"), Index("ix_acquisition_runs_source_started", "source_key", "started_at"))
    id: Mapped[int] = mapped_column(primary_key=True)
    source_key: Mapped[str] = mapped_column(ForeignKey("sources.key"))
    board_id: Mapped[int | None] = mapped_column(ForeignKey("company_boards.id"))
    status: Mapped[str] = mapped_column(String(12), default="running")
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None]
    found: Mapped[int] = mapped_column(Integer, default=0)
    added: Mapped[int] = mapped_column(Integer, default=0)
    closed: Mapped[int] = mapped_column(Integer, default=0)
    waiting: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # found, but left for the next run
    http_status: Mapped[int | None]
    error: Mapped[str | None] = mapped_column(Text)
