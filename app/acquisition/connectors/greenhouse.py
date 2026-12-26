import html
from urllib.parse import quote

from app.acquisition.connectors.base import Board, Connector, Known, Listing, RawJob, listing, rows, when
from app.classification.location import country, work_mode
from app.core.endpoints import GREENHOUSE_API
from app.core.http import Fetcher, NotFound
from app.core.text import html_to_text, unique


class Greenhouse(Connector):
    key = "greenhouse"
    # Above this many new or changed jobs, one large answer is kinder than many small ones.
    one_by_one = 15

    async def fetch(self, board: Board, http: Fetcher, known: Known) -> Listing:
        url = f"{GREENHOUSE_API}/{quote(board.token, safe='')}/jobs"
        # The short list is about 40 times smaller than the one with descriptions, and is enough when nothing changed.
        found = listing([self._job(j) for j in rows((await http.json(url, known)).get("jobs"))])
        changed = [j for j in found.jobs if j.key not in known.jobs or known.jobs[j.key] != j.updated_at]
        if len(changed) > self.one_by_one:
            texts = {str(j.get("id")): self._text(j) for j in rows((await http.json(f"{url}?content=true")).get("jobs"))}
            for job in changed:
                job.description = texts.get(job.key)
        else:
            for job in changed:
                try:
                    job.description = self._text(await http.json(f"{url}/{job.key}"))
                except NotFound:  # closed between the two requests
                    found.listed.discard(job.key)
            found.jobs = [j for j in found.jobs if j.key in found.listed]
        return found

    @staticmethod
    def _text(job: dict) -> str:
        return html_to_text(html.unescape(job.get("content") or ""))

    @staticmethod
    def _job(j: dict) -> RawJob:
        where = str((j.get("location") or {}).get("name") or "")
        locations = unique(*where.replace("|", ";").split(";"))
        return RawJob(
            key=str(j.get("id") or ""), title=str(j.get("title") or ""), url=str(j.get("absolute_url") or ""), locations=locations, country=country(locations),
            work_mode=work_mode(locations), posted_at=when(j.get("first_published") or j.get("updated_at")), updated_at=when(j.get("updated_at")),
        )
