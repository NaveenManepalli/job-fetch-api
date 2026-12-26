from urllib.parse import quote

from app.acquisition.connectors.base import Board, Connector, Known, Listing, RawJob, listing, rows, when
from app.classification.location import country, work_mode
from app.core.endpoints import ASHBY_API
from app.core.http import Fetcher
from app.core.text import html_to_text, unique


class Ashby(Connector):
    key = "ashby"

    async def fetch(self, board: Board, http: Fetcher, known: Known) -> Listing:
        body = await http.json(f"{ASHBY_API}/{quote(board.token, safe='')}?includeCompensation=true", known)
        # A company can hide a job from its page. Its link still works, but it is not meant to be listed.
        return listing([self._job(j) for j in rows(body.get("jobs")) if j.get("isListed") is not False])

    @staticmethod
    def _job(j: dict) -> RawJob:
        locations = unique(j.get("location"), *(x.get("location") for x in j.get("secondaryLocations") or []))
        address = (j.get("address") or {}).get("postalAddress") or {}
        mode = j.get("workplaceType")
        return RawJob(
            key=str(j.get("id") or ""), title=str(j.get("title") or ""), url=str(j.get("jobUrl") or ""), locations=locations, country=country(locations, address.get("addressCountry")),
            work_mode=work_mode(locations, mode, remote=not mode and bool(j.get("isRemote"))), salary=(j.get("compensation") or {}).get("compensationTierSummary") or None,
            team=j.get("team") or j.get("department"), employment_type=j.get("employmentType"), posted_at=when(j.get("publishedAt")),
            description=(j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml"))).strip(),
        )
