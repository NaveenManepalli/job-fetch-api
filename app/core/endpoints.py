"""Addresses and manners per provider. What is asked and how the answer is read stays in each connector."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    parallel: int  # requests at the same time
    pause: float  # seconds between the starts of two requests


PROVIDERS = {
    "greenhouse": Provider(parallel=6, pause=0.05),
    "ashby": Provider(parallel=4, pause=0.1),
    "lever": Provider(parallel=1, pause=1.0),  # its robots.txt asks for one second between requests
    "workable": Provider(parallel=1, pause=1.0),
    "wikidata": Provider(parallel=1, pause=0.5),
    "career_pages": Provider(parallel=1, pause=1.0),  # for each site; more when its robots.txt asks for it
}

GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards"
ASHBY_API = "https://api.ashbyhq.com/posting-api/job-board"
LEVER_API = {"global": "https://api.lever.co/v0/postings", "eu": "https://api.eu.lever.co/v0/postings"}
WORKABLE_API = "https://www.workable.com/api/accounts"
