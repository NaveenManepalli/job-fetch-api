# Job Fetch API

Collects job posts from permitted sources, keeps them in its own database and serves them over a REST API. It works on its own: Job Hut is one possible user of it, not a requirement.

> **Status: version 0.3.0.** It collects real jobs from Greenhouse, Ashby, Lever, Workable and (if you turn it on) company career pages. **Not there yet:** searching by role or experience, reading years and skills, and job boards such as Remote OK.

## Start it

You need Python 3.11 or newer.

```bash
git clone https://github.com/NaveenManepalli/job-fetch-api.git
cd job-fetch-api
python -m venv .venv
.venv\Scripts\activate          # Mac and Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m app collect           # read the job boards: about a minute the first time
python -m app                   # start the API
```

- API: <http://127.0.0.1:8001/api/v1/health>
- Documentation you can try out (Swagger): <http://127.0.0.1:8001/docs>

The jobs are kept in `data/jobfetch.db`, about 120 MB for some 14,000 jobs. No account, key or other program is needed.

## Endpoints

| Address (after `/api/v1`) | What you get |
|---|---|
| `GET /health` | Is the service and its database working? 503 when not |
| `GET /companies?name=&source=&status=&page=&limit=` | The companies it knows, with their job boards |
| `GET /companies/{company_id}` | One company |
| `GET /companies/{company_id}/jobs?status=&page=&limit=` | Its jobs, newest first |
| `GET /jobs/{job_id}` | One job with its description and every place it was seen |
| `GET /yc-companies?q=&category=&field=&batch=&year=&stage=&has_email=&has_careers=&active=&page=&limit=` | Search the saved YC companies |
| `GET /yc-companies/{id}` | One YC company |
| `GET /updates` | When updates are planned, and how the last ones went |
| `GET /sources` | Every source by priority. `built` says whether this version can read it |
| `GET /sources/health` | How each source is doing |

Planned: `GET /jobs/search`, `POST /sources/refresh`, `POST /companies/discover`, `POST /companies/register`.

Every address answers from the local database. A search never uses the internet.

Errors always look like this: `{"error": {"code": "job_not_found", "message": "No job has that id", "details": []}}`.

## Collecting

```bash
python -m app collect                          # boards not read in the last 6 hours
python -m app collect --force                  # all of them
python -m app collect --source lever --company meesho
python -m app add https://jobs.lever.co/acme --name "Acme"      # reads the board first, saves only if it has jobs
python -m app source career_pages on           # turn a source on or off
```

| Source | How it is read |
|---|---|
| Greenhouse, Ashby, Lever | Their public job board APIs. Lever at most once a second, as its robots.txt asks |
| Workable | The public list it documents for companies' own websites |
| Company career pages | Structured data (schema.org `JobPosting`) on pages found through the site's sitemap. **Off at first** |

**Career pages:** only pages that robots.txt allows are read, one a second for each site and 40 new ones for each run, so a large site takes several runs. robots.txt is not the same as a site's terms of use: read those before you turn this on. Tried and working: Adobe, Mastercard, Philips, Synopsys, Boeing, Intuit. ServiceNow and Johnson & Johnson refuse automated requests, so they are not on the list. HCLTech, Walmart, Wipro and EY publish no such data.

What happens when something goes wrong:

- One failing board never stops the others, and keeps its saved jobs. It is tried again after 30 minutes, then after longer waits, up to a day.
- After a 401, 403 or 429 the whole source is left alone for at least an hour. For career pages, only that site.
- A job that is no longer listed is marked closed, never deleted. A board that suddenly shows no jobs is asked a second time before that happens.
- Jobs of a board that could not be read for 7 days become `unknown`.

`tools/compare_with_node.py` compares the result with Job Hut's older Node.js fetcher. On 26 December 2026 all 13,776 jobs from the 100 shared boards were the same in every field compared.

## Updates on chosen days

While the service runs, it updates the database every **Monday and Thursday at 6:00** (this computer's time). A day it was not running is caught up once at the next start, and the first start fills the database. Change the days with `JOBFETCH_UPDATE_DAYS` (`mon,thu`, `daily` or `off`).

| Update | What it asks first |
|---|---|
| `yc_companies` | Which entries changed? Only those are read |
| `yc_websites` | Nothing for websites checked in the last 30 days |
| `jobs` | Each job board: did your answer change? When not, it sends nothing and the saved jobs stay |

```bash
python -m app update                      # what is due now
python -m app update --force              # all of it; unchanged job boards are still not downloaded
python -m app update --only yc_companies
```

## YC companies

The table `yc_companies` starts with 154 companies funded by Y Combinator, from [Wikidata](https://www.wikidata.org) (open data, CC0). **That is a small part of all YC companies, mostly older and better known ones.** YC's own directory is not read, because its [terms of use](https://www.ycombinator.com/legal) forbid robots, scraping and collecting email addresses.

- **Empty means not known.** Nothing is guessed. Wikidata does not know the stage (pre-seed, seed...), so that comes only from your own list. `field` (software or hardware) is read from the words describing a company, and `field_method` says so.
- **Emails** are only those a company published on its own website, with the page in `email_page`. `email_kind` is `jobs` (for applicants), `contact` (a general address) or `given` (from your list). robots.txt is followed, at most five pages for each site. Read a site's terms before you use this for more.
- **To refresh the list,** set `JOBFETCH_CONTACT` to an email or web address. Wikidata only answers programs that say who runs them, and sees this address. Without it, the starting list stays as it is.

Add companies from a list you made yourself or have permission to use. Only `name` is required, and your values are never overwritten by an update:

```csv
name,website,batch,funded_year,stage,niche,category,field,email,careers_url
Acme,acme.com,Summer 2025,,Seed,invoices for clinics,Fintech,software,,
```

```bash
python -m app yc-import my-companies.csv
python -m app yc-check acme               # look on its website now
```

## Settings

All optional. Copy `.env.example` to `.env` to change them; it explains each one. The service answers only this computer, and refuses to start on any other address without `JOBFETCH_API_KEY`.

## Database

SQLite by default: one file, nothing to install. For PostgreSQL, install `psycopg[binary]` and set `JOBFETCH_DATABASE_URL`. Version 0.3.0 was tested on SQLite; the last PostgreSQL test run was on the version before it. To run the tests on PostgreSQL, set `JOBFETCH_TEST_URL` to an **empty** test database: everything in it is deleted.

| Table | Holds |
|---|---|
| `sources` | Where jobs come from: priority, on or off, last success, last error |
| `companies`, `company_boards` | Companies, and their name in each hiring system, with how we know it |
| `jobs`, `job_descriptions` | One row per opening |
| `job_sources` | Every place an opening was seen, with the original link |
| `job_verifications` | Each check whether a job is still open |
| `dedupe_records` | Why two posts were counted as one |
| `acquisition_runs` | Each collecting run and its result |
| `yc_companies` | Companies funded by Y Combinator |
| `update_tasks` | When each planned update last ran, and its result |
| `skipped_pages` | Career pages without usable job data, not read again for 30 days |

The definitions are in `app/storage/models.py`. Tables change only through the files in `app/storage/migrations/versions/`, and are brought up to date at every start.

```bash
python -m app migrate            # update the tables without starting the service
python -m app backup             # copy the database to backups/, also while it runs (SQLite)
alembic revision --autogenerate -m "what changed"   # after changing models.py
```

To restore, stop the service, delete `data/jobfetch.db-wal` and `data/jobfetch.db-shm`, and copy the backup over `data/jobfetch.db`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

They use no internet.
