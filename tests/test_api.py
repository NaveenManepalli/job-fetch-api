import json
import logging

import pytest
from conftest import make_job
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.main import create_app

KEY = "a-long-enough-key"


def test_health(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() | {"uptime_seconds": 0} == {"service": "job-fetch", "version": "0.3.0", "status": "ok", "database": "ok", "schema_revision": "0003",
                                                "uptime_seconds": 0, "companies": 113, "open_jobs": 0}


def test_health_says_down_when_the_database_is_unusable(client: TestClient) -> None:
    with client.app.state.database.engine.begin() as c:
        c.execute(text("ALTER TABLE jobs RENAME TO gone"))
    r = client.get("/api/v1/health")
    assert r.status_code == 503 and r.json()["database"] == "down"
    r = client.get("/api/v1/jobs/x")
    assert r.status_code == 503 and "gone" not in r.text and "SELECT" not in r.text


def test_companies(client: TestClient) -> None:
    body = client.get("/api/v1/companies", params={"limit": 5, "page": 2}).json()
    assert (body["total"], len(body["items"]), body["page"]) == (113, 5, 2)
    assert client.get("/api/v1/companies", params={"source": "lever"}).json()["total"] == 16
    assert client.get("/api/v1/companies", params={"name": "ADYEN"}).json()["items"][0]["boards"][0]["token"] == "adyen"
    assert client.get("/api/v1/companies", params={"name": "%"}).json()["total"] == 113  # punctuation only is no filter
    assert client.get("/api/v1/companies/adyen").json()["status"] == "candidate"
    missing = client.get("/api/v1/companies/nobody")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "company_not_found"


def test_jobs(client: TestClient) -> None:
    with client.app.state.database.session() as s:
        s.add_all([make_job(1), make_job(2), make_job(3, status="closed")])
    body = client.get("/api/v1/companies/adyen/jobs").json()
    assert [j["id"] for j in body["items"]] == ["greenhouse-adyen-2", "greenhouse-adyen-1"], "newest first, closed ones left out"
    assert client.get("/api/v1/companies/adyen/jobs", params={"status": "all"}).json()["total"] == 3
    assert client.get("/api/v1/companies/adyen").json()["open_jobs"] == 2
    job = client.get("/api/v1/jobs/greenhouse-adyen-1").json()
    assert job["description"] == "Build things" and job["company"] == "Adyen" and job["sources"][0]["source"] == "greenhouse"
    assert job["experience"]["method"] == "unknown" and job["posted_at"].startswith("2026-01-01T00:00:00")
    assert client.get("/api/v1/jobs/nothing").json()["error"]["code"] == "job_not_found"
    assert client.get("/api/v1/companies/nobody/jobs").status_code == 404


def test_sources_never_claim_more_than_is_built(client: TestClient) -> None:
    sources = client.get("/api/v1/sources").json()
    assert [s["priority"] for s in sources] == sorted(s["priority"] for s in sources) and len(sources) == 11
    assert {s["key"] for s in sources if s["built"]} == {"greenhouse", "ashby", "lever", "workable", "career_pages"}
    states = {s["key"]: s["state"] for s in client.get("/api/v1/sources/health").json()}
    assert (states["greenhouse"], states["career_pages"], states["naukri"]) == ("never_run", "off", "not_built")


@pytest.mark.parametrize("path", ["/companies?limit=0", "/companies?limit=101", "/companies?page=x", "/companies?status=great", "/companies/adyen/jobs?status=x"])
def test_wrong_values_are_refused(client: TestClient, path: str) -> None:
    r = client.get(f"/api/v1{path}")
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request" and r.json()["error"]["details"][0]["field"]


def test_unknown_paths_methods_and_hosts(client: TestClient) -> None:
    assert client.get("/api/v1/nope").json()["error"]["code"] == "not_found"
    assert client.post("/api/v1/companies").status_code == 405
    assert client.get("/api/v1/companies", headers={"Host": "evil.com"}).status_code == 400


def test_docs(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert set(client.get("/openapi.json").json()["paths"]) == {f"/api/v1/{p}" for p in (
        "health", "jobs/{job_id}", "companies", "companies/{company_id}", "companies/{company_id}/jobs", "sources", "sources/health", "yc-companies", "yc-companies/{company_id}", "updates")}


def test_key(url: str) -> None:
    with TestClient(create_app(Settings(database_url=url, api_key=KEY)), base_url="http://localhost") as c:
        assert c.get("/api/v1/health").status_code == 200
        for headers in ({}, {"X-API-Key": "wrong"}, {"X-API-Key": "é".encode()}):
            assert c.get("/api/v1/companies", headers=headers).status_code == 401
        assert c.get("/api/v1/companies", headers={"X-API-Key": KEY}).status_code == 200


def test_settings_refuse_an_open_service_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for bad in ({"host": "0.0.0.0"}, {"api_key": "short"}, {"port": 0}):
        with pytest.raises(ValidationError):
            Settings(**bad)
    monkeypatch.setenv("JOBFETCH_ALLOWED_HOSTS", "localhost, jobs.example.com")
    monkeypatch.setenv("JOBFETCH_DATABASE_URL", "")
    settings = Settings(host="0.0.0.0", api_key=KEY)
    assert settings.allowed_hosts == ["localhost", "jobs.example.com"] and settings.database_url.get_secret_value().startswith("sqlite:///")
    assert KEY not in repr(settings)


def test_data_survives_a_restart(url: str) -> None:
    for start in (1, 2):
        with TestClient(create_app(Settings(database_url=url)), base_url="http://localhost") as c:
            if start == 1:
                with c.app.state.database.session() as s:
                    s.add(make_job(1))
            assert c.get("/api/v1/health").json()["open_jobs"] == 1


def test_logs_are_json() -> None:
    record = logging.makeLogRecord({"msg": "hello %s", "args": ("you",), "levelname": "INFO", "name": "x", "status": 200})
    line = json.loads(JsonFormatter().format(record))
    assert (line["message"], line["status"], line["level"]) == ("hello you", 200, "info")
