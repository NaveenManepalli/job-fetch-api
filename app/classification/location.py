"""Country and work mode from what a source says. Phase 5 adds more countries by adding to data/places.json."""

import json
import re
from pathlib import Path

_PLACES = json.loads((Path(__file__).resolve().parents[1] / "data" / "places.json").read_text(encoding="utf-8"))
_PATTERNS = {code: re.compile(rf"\b(?:{'|'.join(p['names'] + p['cities'])})\b", re.I) for code, p in _PLACES.items()}
_NAMES = {name: code for code, p in _PLACES.items() for name in p["names"]}
_REMOTE = re.compile(r"\b(?:remote|anywhere|work from home|wfh|distributed)\b", re.I)


def country(locations: list[str], given: str | None = None) -> str | None:
    """A two-letter code when it is known. A place in the text wins, because it is what applicants see."""
    text = " ; ".join(locations)
    for code, pattern in _PATTERNS.items():
        if pattern.search(text):
            return code
    given = (given or "").strip()
    if not given:
        return None
    return _NAMES.get(given.lower()) or (given.upper() if re.fullmatch(r"[A-Za-z]{2}", given) else given[:80])


def says_remote(*texts: str) -> bool:
    return any(_REMOTE.search(t) for t in texts)


def work_mode(locations: list[str], given: str | None = None, *, remote: bool = False) -> str:
    word = re.sub(r"[^a-z]", "", (given or "").lower())
    if remote or word in {"remote", "fullyremote", "telecommute"} or says_remote(*locations):
        return "remote"
    if word == "hybrid" or any(re.search(r"\bhybrid\b", x, re.I) for x in locations):
        return "hybrid"
    return "onsite" if word in {"onsite", "inoffice", "office"} else "unknown"
