"""Compares this service's jobs with those of Job Hut's older Node.js fetcher, field by field.

1. In job-hut/job-fetch-api:  node cli.mjs refresh --keep all --dir FOLDER
2. Here, right after it:      python -m app collect --force
3. Here:                      python tools/compare_with_node.py FOLDER/all [--show 5]
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import joinedload  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.storage.database import Database  # noqa: E402
from app.storage.models import Job  # noqa: E402


def same_text(a: str | None, b: str | None) -> bool:
    return " ".join((a or "").split()) == " ".join((b or "").split())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--show", type=int, default=3)
    args = parser.parse_args()
    node = {j["id"]: j for f in args.folder.glob("*.json") for j in json.loads(f.read_text(encoding="utf-8"))["jobs"]}
    database = Database(get_settings().database_url.get_secret_value())
    with database.session() as session:
        mine = {j.id: j for j in session.scalars(select(Job).where(Job.status == "open").options(joinedload(Job.description))) if j.id.split("-")[0] in ("greenhouse", "lever", "ashby")}
        both = node.keys() & mine.keys()
        print(f"Node.js {len(node)}, Python {len(mine)}, in both {len(both)}, only Node.js {len(node.keys() - mine.keys())}, only Python {len(mine.keys() - node.keys())}")
        for name, ids in (("only Node.js", node.keys() - mine.keys()), ("only Python", mine.keys() - node.keys())):
            print(f"  {name}: {dict(Counter('-'.join(i.split('-')[:2]) for i in ids).most_common(6))}")
        different: dict[str, list] = defaultdict(list)
        for i in both:
            a, b = node[i], mine[i]
            posted = datetime.fromisoformat(a["postedAt"].replace("Z", "+00:00")) if a["postedAt"] else None
            checks = {
                "title": (a["title"], b.title, same_text(a["title"], b.title)), "url": (a["url"], b.apply_url, a["url"] == b.apply_url), "locations": (a["locations"], b.locations, a["locations"] == b.locations),
                "remote": (a["remote"], b.work_mode, a["remote"] == (b.work_mode == "remote")), "salary": (a["salary"], b.salary, same_text(a["salary"], b.salary)), "team": (a["team"], b.team, same_text(a["team"], b.team)),
                "posted": (posted, b.posted_at, posted == b.posted_at if not posted or not b.posted_at else abs((posted - b.posted_at).total_seconds()) < 1),
            }
            if a.get("description") is not None:
                body = b.description.body if b.description else ""
                checks["description"] = (a["description"][:80], body[:80], same_text(a["description"], body))
            for field, (x, y, same) in checks.items():
                if not same:
                    different[field].append((i, x, y))
        print("Fields that differ:", {k: len(v) for k, v in different.items()} or "none")
        for field, cases in different.items():
            for case in cases[: args.show]:
                print(f"  {field}:", *case, sep=" | ")
        print("Without a description here:", sum(1 for j in mine.values() if not j.description or not j.description.body))


main()
