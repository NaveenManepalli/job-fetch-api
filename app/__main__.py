"""The command line: python -m app --help"""

import argparse
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

import uvicorn
from pydantic import ValidationError

from app.acquisition import BUILT
from app.acquisition.manager import FRESH, Collector
from app.core.config import ROOT, get_settings
from app.core.http import FetchError, new_client
from app.core.logging import setup_logging
from app.main import create_app
from app.registry.register import register
from app.registry.seed import seed
from app.scheduler import Updater
from app.storage.database import Database
from app.storage.models import Source
from app.storage.repositories.yc import YcRepository
from app.yc.service import YcService, read_csv


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="start the API (this is also the default)")
    commands.add_parser("migrate", help="update the tables")
    backup = commands.add_parser("backup", help="copy a SQLite database")
    backup.add_argument("--to", type=Path)
    collect = commands.add_parser("collect", help="read the job boards now")
    collect.add_argument("--source", action="append", choices=sorted(BUILT))
    collect.add_argument("--company", help="a company id, e.g. adyen")
    collect.add_argument("--force", action="store_true", help="also boards read in the last 6 hours")
    add = commands.add_parser("add", help="add a company from a link to its job page")
    add.add_argument("url")
    add.add_argument("--name", required=True)
    source = commands.add_parser("source", help="turn a source on or off")
    source.add_argument("key", choices=sorted(BUILT))
    source.add_argument("state", choices=["on", "off"])
    update = commands.add_parser("update", help="do the planned updates now, if they are due")
    update.add_argument("--force", action="store_true", help="also when they are not due; unchanged data is still not downloaded")
    update.add_argument("--only", choices=["yc_companies", "yc_websites", "jobs"], help="just this one, due or not")
    own = commands.add_parser("yc-import", help="add your own list of YC companies from a CSV file")
    own.add_argument("file", type=Path)
    look = commands.add_parser("yc-check", help="look on one YC company's website for its careers page and email")
    look.add_argument("company", help="its id, e.g. airbnb")
    return parser.parse_args()


async def _add(database: Database, url: str, name: str) -> str:
    async with new_client() as client:
        company, jobs, added = await register(database, client, url, name)
    return f"{'Added' if added else 'Already known'}: {company}, {jobs} jobs listed. Read them with: python -m app collect --company {company}"


def run(args: argparse.Namespace, database: Database) -> str:
    if args.command == "backup":
        return f"Saved {database.backup(args.to or ROOT / 'backups' / f'jobfetch-{datetime.now():%Y-%m-%d-%H%M%S}.db')}"
    database.migrate()
    added = seed(database)
    if args.command == "migrate":
        return f"Database is at version {database.revision()}. Company boards added: {added}"
    if args.command == "add":
        return asyncio.run(_add(database, args.url, args.name))
    if args.command == "source":
        with database.session() as session:
            session.get_one(Source, args.key).enabled = args.state == "on"
        return f"{args.key} is {args.state}"
    if args.command == "update":
        updater = Updater(database, get_settings())
        keys = [args.only] if args.only else list(updater.tasks) if args.force else updater.due()
        return "\n".join(f"{k}: {v}" for k, v in asyncio.run(updater.run(keys)).items()) or "Nothing is due"
    if args.command == "yc-import":
        rows = read_csv(args.file)
        with database.session() as session:
            new, known = YcRepository(session).save(rows, "own_list", own=True)
        return f"{new} companies added, {known} updated. Their websites are checked at the next update, or now with: python -m app update --only yc_websites"
    if args.command == "yc-check":
        with database.session() as session:
            if YcRepository(session).get(args.company) is None:
                raise RuntimeError(f"no YC company has the id {args.company}")
        return asyncio.run(YcService(database).check_sites(company_id=args.company))
    report = asyncio.run(Collector(database).collect(args.source, company_id=args.company, max_age=timedelta(0) if args.force else FRESH))
    lines = [f"Read {report.read} boards ({report.unchanged} unchanged, not downloaded): {report.found} jobs listed, {report.added} new, {report.closed} closed, {report.waiting} left for the next run"]
    lines += [f"Not asked: {key} ({why})" for key, why in report.skipped.items()] + [f"Failed: {x}" for x in report.failed]
    return "\n".join(lines)


def main() -> int:
    args = arguments()
    try:
        settings = get_settings()
    except ValidationError as e:
        print("Error in the settings:", *(f"- {x['msg']}" for x in e.errors()), sep="\n", file=sys.stderr)
        return 1
    if args.command in (None, "serve"):
        uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_config=None, server_header=False)
        return 0
    setup_logging("WARNING")
    database = Database(settings.database_url.get_secret_value())
    try:
        print(run(args, database))
        return 0
    except (RuntimeError, FileExistsError, FetchError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    finally:
        database.close()


if __name__ == "__main__":
    sys.exit(main())
