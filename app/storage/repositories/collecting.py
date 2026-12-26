"""Saves what a connector read. One call is one transaction: a board is saved completely or not at all."""

import hashlib
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, joinedload

from app.acquisition.connectors.base import Board, Known, Listing, RawJob
from app import __version__
from app.core.http import NotFound, Refused
from app.core.text import plain
from app.storage.models import AcquisitionRun, CompanyBoard, Job, JobDescription, JobSource, JobVerification, SkippedPage, Source, utcnow

RETRY_SKIPPED = timedelta(days=30)
FIRST_RETRY, LONGEST_RETRY = timedelta(minutes=30), timedelta(hours=24)
UNREADABLE_AFTER = timedelta(days=7)


class EmptyAnswer(Exception):
    """A board that had jobs suddenly shows none. Believed only when it says so twice."""


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class CollectingRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def due(self, source: str, max_age: timedelta, company_id: str | None = None) -> list[Board]:
        """Boards of a source that should be read now. A failing board waits longer each time."""
        now = utcnow()
        query = select(CompanyBoard).options(joinedload(CompanyBoard.company)).where(CompanyBoard.source_key == source).order_by(CompanyBoard.last_checked_at.nulls_first(), CompanyBoard.id)
        if company_id:
            query = query.where(CompanyBoard.company_id == company_id)
        found = []
        for b in self.session.scalars(query):
            wait = max_age
            if b.consecutive_failures and max_age:
                wait = min(FIRST_RETRY * 2 ** min(b.consecutive_failures - 1, 10), LONGEST_RETRY)
            if (b.paused_until and b.paused_until > now) or (b.last_checked_at and now - b.last_checked_at < wait):
                continue
            found.append(Board(b.id, b.company.name, source, b.token, b.region))
        return found

    def start(self, board: Board) -> tuple[int, Known]:
        run = AcquisitionRun(source_key=board.source, board_id=board.id)
        self.session.add(run)
        prefix = f"{board.token}-"
        jobs = self.session.execute(select(JobSource.external_id, JobSource.source_updated_at).where(JobSource.board_id == board.id))
        skipped = self.session.scalars(select(SkippedPage.key).where(SkippedPage.board_id == board.id, SkippedPage.seen_at > utcnow() - RETRY_SKIPPED))
        known = Known({external.removeprefix(prefix): updated for external, updated in jobs}, set(skipped), self._mark(board.id))
        self.session.flush()
        return run.id, known

    def _mark(self, board_id: int) -> str | None:
        # A new version may read the same answer better, so it always reads everything once.
        version, _, mark = (self.session.get_one(CompanyBoard, board_id).answer_mark or "").partition("|")
        return mark if version == __version__ and mark else None

    def unchanged(self, run_id: int, board: Board) -> dict[str, int]:
        """The source says nothing changed since the last save: what was open still is."""
        now = utcnow()
        row, source, run = self.session.get_one(CompanyBoard, board.id), self.session.get_one(Source, board.source), self.session.get_one(AcquisitionRun, run_id)
        mine = select(JobSource.job_id).where(JobSource.board_id == board.id)
        seen = self.session.execute(update(Job).where(Job.id.in_(mine), Job.status != "closed").values(status="open", last_seen_at=now, last_verified_at=now)).rowcount
        self.session.execute(update(JobSource).where(JobSource.job_id.in_(select(Job.id).where(Job.id.in_(mine), Job.status == "open")), JobSource.board_id == board.id).values(last_seen_at=now))
        row.status, row.last_checked_at, row.last_success_at, row.last_error, row.consecutive_failures, row.paused_until = "active", now, now, None, 0, None
        source.last_success_at, source.consecutive_failures, source.last_error = now, 0, None
        run.status, run.finished_at, run.found = "ok", now, seen
        return {"found": seen, "unchanged": 1}

    def save(self, run_id: int, board: Board, listing: Listing, mark: str | None = None) -> dict[str, int]:
        now = utcnow()
        row = self.session.get_one(CompanyBoard, board.id)
        prefix = f"{board.token}-"
        query = select(JobSource).where(JobSource.board_id == board.id).options(joinedload(JobSource.job).joinedload(Job.description))
        saved = {s.external_id.removeprefix(prefix): s for s in self.session.scalars(query)}
        open_now = [k for k, s in saved.items() if s.job.status != "closed"]
        if not listing.listed and open_now and row.empty_answers == 0:
            row.empty_answers = 1
            raise EmptyAnswer(f"the board shows no jobs, but had {len(open_now)}. It is asked again before they are marked closed")
        row.empty_answers = 0

        added = 0
        for raw in listing.jobs:
            source = saved.get(raw.key)
            if source is None:
                source = self._add(board, row, raw, now)
                added += 1
            else:
                self._update(source.job, raw)
            if raw.description is not None:
                self._describe(source.job, raw.description, now)
                source.source_updated_at = raw.updated_at
            source.url = raw.url
            saved[raw.key] = source
        closed = 0
        for key, source in saved.items():
            job, over = source.job, source.job.valid_through is not None and source.job.valid_through < now.date()
            if key in listing.listed and not over:
                if job.status == "closed":
                    self.session.add(JobVerification(job=job, status="open", detail="listed again", checked_at=now))
                job.status, job.closed_at, job.last_seen_at, job.last_verified_at, source.last_seen_at = "open", None, now, now, now
            elif job.status != "closed":
                job.status, job.closed_at, job.last_verified_at = "closed", now, now
                self.session.add(JobVerification(job=job, status="closed", detail="its closing date has passed" if over else "no longer listed", checked_at=now))
                closed += 1
        for key, reason in listing.skipped.items():
            self.session.merge(SkippedPage(board_id=board.id, key=key, reason=reason, seen_at=now))

        row.status, row.last_checked_at, row.last_success_at = "active", now, now
        row.answer_mark = f"{__version__}|{mark}" if mark and len(mark) < 200 else None
        row.last_error, row.consecutive_failures, row.paused_until = None, 0, None
        if listing.listed and row.verified_at is None:
            row.verified_at, row.evidence = now, f"Answered with {len(listing.listed)} open jobs"
        if listing.listed:
            row.company.status = "verified"
        src = self.session.get_one(Source, board.source)
        src.last_success_at, src.consecutive_failures, src.last_error = now, 0, None
        run = self.session.get_one(AcquisitionRun, run_id)
        run.status, run.finished_at, run.found, run.added, run.closed, run.waiting = "ok", now, len(listing.listed), added, closed, listing.waiting
        return {"found": run.found, "added": added, "closed": closed, "waiting": listing.waiting}

    def _add(self, board: Board, row: CompanyBoard, raw: RawJob, now: datetime) -> JobSource:
        external = f"{board.token}-{raw.key}"
        job = Job(id=f"{board.source.replace('_', '-')}-{external}", company_id=row.company_id, apply_url=raw.url, first_seen_at=now, last_seen_at=now)
        self._update(job, raw)
        source = JobSource(job=job, source_key=board.source, board_id=board.id, external_id=external, url=raw.url, first_seen_at=now, last_seen_at=now)
        self.session.add(source)
        return source

    @staticmethod
    def _update(job: Job, raw: RawJob) -> None:
        job.title = raw.title.strip()[:500]
        job.normalized_title = plain(job.title)
        job.locations, job.country, job.work_mode = raw.locations, raw.country, raw.work_mode
        job.salary, job.team, job.employment_type = (raw.salary or "")[:255] or None, (raw.team or "")[:255] or None, (raw.employment_type or "")[:40] or None
        job.posted_at, job.valid_through, job.apply_url = raw.posted_at, raw.valid_through, raw.url
        # Used in Phase 5 to find the same opening in several sources.
        job.dedupe_key = digest("|".join([job.company_id, job.normalized_title, *sorted(plain(x) for x in raw.locations)]))

    @staticmethod
    def _describe(job: Job, body: str, now: datetime) -> None:
        mark = digest(body)
        if job.description is None:
            job.description = JobDescription(body=body, hash=mark, fetched_at=now)
        elif job.description.hash != mark:
            job.description.body, job.description.hash, job.description.fetched_at = body, mark, now

    def fail(self, run_id: int, board: Board, error: Exception, *, whole_source: bool) -> None:
        now = utcnow()
        row, source, run = self.session.get_one(CompanyBoard, board.id), self.session.get_one(Source, board.source), self.session.get_one(AcquisitionRun, run_id)
        row.last_checked_at, row.last_error = now, str(error)[:500]
        row.consecutive_failures += 1
        if isinstance(error, EmptyAnswer):
            row.empty_answers = 1
        if isinstance(error, NotFound):
            row.status = "unavailable"
        run.status, run.finished_at, run.error, run.http_status = "failed", now, str(error)[:500], getattr(error, "status", None)
        # One wrong company name says nothing about the whole source.
        if not isinstance(error, NotFound | EmptyAnswer):
            source.last_failure_at, source.last_error = now, f"{board.company}: {error}"[:500]
            source.consecutive_failures += 1
        if isinstance(error, Refused):
            until = now + timedelta(seconds=error.wait)
            if whole_source:
                source.paused_until = until
            else:
                row.paused_until = until

    def abandon(self, run_id: int) -> None:
        self.session.execute(update(AcquisitionRun).where(AcquisitionRun.id == run_id, AcquisitionRun.status == "running").values(status="interrupted", finished_at=utcnow()))

    def tidy(self) -> int:
        """Jobs of boards that could not be read for a week may be closed, so they stop counting as open."""
        unread = select(CompanyBoard.id).where(CompanyBoard.last_success_at < utcnow() - UNREADABLE_AFTER)
        jobs = select(JobSource.job_id).where(JobSource.board_id.in_(unread))
        self.session.execute(update(AcquisitionRun).where(AcquisitionRun.status == "running", AcquisitionRun.started_at < utcnow() - timedelta(hours=2)).values(status="interrupted", finished_at=utcnow()))
        self.session.execute(delete(SkippedPage).where(SkippedPage.seen_at < utcnow() - RETRY_SKIPPED))
        return self.session.execute(update(Job).where(Job.id.in_(jobs), Job.status == "open").values(status="unknown")).rowcount
