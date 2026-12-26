from urllib.parse import quote

from app.acquisition.connectors.base import Board, Connector, Known, Listing, RawJob, listing, rows, when
from app.classification.location import country, work_mode
from app.core.endpoints import WORKABLE_API
from app.core.http import Fetcher
from app.core.text import html_to_text, unique


class Workable(Connector):
    """The public list Workable documents for showing a company's jobs on its own website."""

    key = "workable"

    async def fetch(self, board: Board, http: Fetcher, known: Known) -> Listing:
        body = await http.json(f"{WORKABLE_API}/{quote(board.token, safe='')}?details=true", known)
        # A job open in several cities comes once per city, with the same code.
        jobs: dict[str, RawJob] = {}
        for job in map(self._job, rows(body.get("jobs"))):
            if job.key in jobs:
                jobs[job.key].locations = unique(*jobs[job.key].locations, *job.locations)
            else:
                jobs[job.key] = job
        return listing(list(jobs.values()))

    @staticmethod
    def _job(j: dict) -> RawJob:
        places = [p for p in j.get("locations") or [] if not p.get("hidden")] or [{"city": j.get("city"), "region": j.get("state"), "country": j.get("country")}]
        locations = unique(*(", ".join(unique(p.get("city"), p.get("region"), p.get("country"))) for p in places))
        return RawJob(
            key=str(j.get("shortcode") or ""), title=str(j.get("title") or ""), url=str(j.get("url") or ""), locations=locations,
            country=country(locations, places[0].get("countryCode") or places[0].get("country")), work_mode=work_mode(locations, j.get("workplace_type"), remote=bool(j.get("telecommuting"))),
            team=j.get("department") or None, employment_type=j.get("employment_type") or None, posted_at=when(j.get("published_on") or j.get("created_at")),
            description=html_to_text(j.get("description")),
        )
