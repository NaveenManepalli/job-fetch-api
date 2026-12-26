from urllib.parse import quote

from app.acquisition.connectors.base import Board, Connector, Known, Listing, RawJob, listing, rows, when
from app.classification.location import country, work_mode
from app.core.endpoints import LEVER_API
from app.core.http import Fetcher
from app.core.text import html_to_text, unique


class Lever(Connector):
    key = "lever"

    async def fetch(self, board: Board, http: Fetcher, known: Known) -> Listing:
        return listing([self._job(j) for j in rows(await http.json(f"{LEVER_API[board.region]}/{quote(board.token, safe='')}?mode=json", known))])

    @staticmethod
    def _job(j: dict) -> RawJob:
        about, pay = j.get("categories") or {}, j.get("salaryRange") or {}
        locations = unique(*(about.get("allLocations") or []), about.get("location"))
        amount = " – ".join(unique(*(str(pay[k]) for k in ("min", "max") if pay.get(k))))
        parts = [j.get("descriptionPlain"), *(f"{x.get('text') or ''}\n{html_to_text(x.get('content'))}" for x in j.get("lists") or []), j.get("additionalPlain")]
        return RawJob(
            key=str(j.get("id") or ""), title=str(j.get("text") or ""), url=str(j.get("hostedUrl") or ""), locations=locations, country=country(locations, j.get("country")),
            work_mode=work_mode(locations, j.get("workplaceType")), salary=f"{amount} {pay.get('currency') or ''}".strip() if amount else None, team=about.get("team"),
            employment_type=about.get("commitment"), posted_at=when(j.get("createdAt")), description="\n\n".join(p for p in parts if p).strip(),
        )
