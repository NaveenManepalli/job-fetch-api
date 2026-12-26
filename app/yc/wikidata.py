"""Reads YC companies from Wikidata: an open database (CC0) with an official API for programs. YC's own website forbids robots.

One small request says which entries changed. Only those are read.
"""

import re
from urllib.parse import urlencode, urlsplit

from app.core.http import FetchError, Fetcher
from app.core.text import unique
from app.yc.fields import NOT_FOR_JOBS, infer_field

API = "https://www.wikidata.org/w/api.php"
YC, HUMAN = "Q2616400", "Q5"
# What it is (P31) says little when it is one of these.
GENERIC = {"business", "company", "public company", "privately held company", "enterprise", "startup company", "organization", "technology company", "website", "dot-com company",
           "software company", "software", "application software", "client", "corporation"}
BATCH_AT_ONCE = 50


async def _ask(http: Fetcher, **parameters: object) -> dict:
    answer = await http.json(f"{API}?{urlencode({'format': 'json', 'formatversion': 2} | parameters)}")
    if not isinstance(answer, dict) or "error" in answer:
        raise FetchError("Wikidata could not answer now")
    return answer


async def _search(http: Fetcher, query: str) -> dict[str, str]:
    """Entry -> its revision number, which changes with every edit."""
    found, more = {}, {}
    while True:
        answer = await _ask(http, action="query", generator="search", gsrsearch=query, gsrlimit=500, prop="info", **more)
        found |= {p["title"]: str(p["lastrevid"]) for p in answer.get("query", {}).get("pages", []) if "lastrevid" in p}
        if "continue" not in answer:
            return found
        more = answer["continue"]


async def revisions(http: Fetcher) -> dict[str, str]:
    programs = await _search(http, f"haswbstatement:P664={YC}")  # "Y Combinator Winter 2013" and so on
    in_one_of = "|".join([f"P1951={YC}", f"P1344={YC}", *(f"P1344={p}" for p in sorted(programs))])  # investor, or took part in
    found = await _search(http, f"haswbstatement:{in_one_of} -haswbstatement:P31={HUMAN}")
    if not found:
        raise FetchError("Wikidata listed no YC companies, which can't be right")
    return found


async def _entities(http: Fetcher, ids: list[str], props: str) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for i in range(0, len(ids), BATCH_AT_ONCE):
        found |= (await _ask(http, action="wbgetentities", ids="|".join(ids[i : i + BATCH_AT_ONCE]), props=props, languages="en|mul")).get("entities", {})
    return found


def _values(entity: dict, prop: str) -> list[tuple[object, dict]]:
    """The values that are still true, the preferred ones first, each with its details."""
    rows = [s for s in entity.get("claims", {}).get(prop, []) if s.get("rank") != "deprecated" and "P582" not in s.get("qualifiers", {})]
    rows.sort(key=lambda s: s.get("rank") != "preferred")
    return [(s["mainsnak"]["datavalue"]["value"], s.get("qualifiers", {})) for s in rows if "datavalue" in s.get("mainsnak", {})]


def _links(entity: dict, prop: str) -> list[str]:
    return [v["id"] for v, _ in _values(entity, prop) if isinstance(v, dict) and "id" in v]


def _year(value: object) -> int | None:
    m = re.match(r"\+(\d{4})", str(value.get("time"))) if isinstance(value, dict) else None
    return int(m[1]) if m else None


def _label(entity: dict | None) -> str | None:
    labels = (entity or {}).get("labels", {})
    return (labels.get("en") or labels.get("mul") or {}).get("value")


async def read(http: Fetcher, ids: list[str]) -> list[dict]:
    entities = await _entities(http, ids, "labels|descriptions|claims|info")
    named = sorted({i for e in entities.values() for p in ("P452", "P31", "P1344", "P1056") for i in _links(e, p)})
    labels = {i: _label(e) for i, e in (await _entities(http, named, "labels")).items()}
    return [c for i, e in entities.items() if (c := company(i, e, labels))]


def company(ref: str, entity: dict, labels: dict[str, str | None]) -> dict | None:
    name = _label(entity)
    if not name:
        return None
    named = lambda prop: unique(*(labels.get(i) for i in _links(entity, prop)))  # noqa: E731
    batch = next((m[1] for x in named("P1344") if (m := re.fullmatch(r"Y Combinator ((?:Winter|Spring|Summer|Fall) \d{4})", x))), None)
    dated = [y for v, details in _values(entity, "P1951") if isinstance(v, dict) and v.get("id") == YC
             for q in details.get("P585", []) + details.get("P580", []) if (y := _year(q.get("datavalue", {}).get("value")))]
    sites = [v for v, _ in _values(entity, "P856") if isinstance(v, str) and urlsplit(v).hostname and not urlsplit(v).hostname.endswith(".onion")]
    kinds, products = [x for x in named("P31") if x.lower() not in GENERIC], named("P1056")
    about = (entity.get("descriptions", {}).get("en") or {}).get("value")
    niche = about if about and about.lower() not in GENERIC else ", ".join(products[:3]) or None
    category = ", ".join((named("P452") or kinds)[:3]) or None
    email = next((v.removeprefix("mailto:") for v, _ in _values(entity, "P968") if isinstance(v, str) and not NOT_FOR_JOBS.search(v.split("@")[0])), None)
    field = infer_field(niche, category, *named("P31"), *products)
    return {
        "source_ref": ref, "source_revision": str(entity.get("lastrevid") or ""), "name": name[:255], "website": sites[0] if sites else None, "batch": batch,
        "funded_year": int(batch[-4:]) if batch else min(dated, default=None), "closed_year": next((_year(v) for v, _ in _values(entity, "P576")), None),
        "niche": niche, "category": category[:255] if category else None, "field": field, "field_method": "unknown" if field == "unknown" else "inferred",
        **({"email": email, "email_kind": "contact", "email_page": f"https://www.wikidata.org/wiki/{ref}"} if email else {}),
    }
