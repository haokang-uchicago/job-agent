"""End-to-end collection with every HTTP call answered from saved samples."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from agent.config import load_config
from collect import pipeline
from db.database import connect, init_db

FIX = Path(__file__).parent / "fixtures"
NOW = datetime.fromtimestamp(1794100000, ZoneInfo("America/Chicago"))


def handler(req: httpx.Request) -> httpx.Response:
    url = str(req.url)
    if "raw.githubusercontent.com" in url:
        if "vanshb03" in url:
            return httpx.Response(200, json=[])
        name = "simplify_intern_sample.json" if "Internships" in url else "simplify_newgrad_sample.json"
        return httpx.Response(200, content=(FIX / "github_lists" / name).read_bytes())
    if "boards-api.greenhouse.io/v1/boards/tempus/" in url:
        # the board lists the same Tempus posting that the GitHub list already has
        return httpx.Response(200, json={"jobs": [{"title": "Data Scientist Intern, Summer 2027", "company_name": "Tempus",
                                                   "absolute_url": "https://job-boards.greenhouse.io/tempus/jobs/123",
                                                   "location": {"name": "Chicago, IL"}}]})
    if "myworkdayjobs.com/wday/cxs/" in url:
        return httpx.Response(200, content=(FIX / "boards" / "workday_search.json").read_bytes())
    return httpx.Response(404)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline.workday.time, "sleep", lambda s: None)
    # enrich / H-1B have their own tests; here they find nothing closed
    monkeypatch.setattr(pipeline, "enrich_and_h1b", lambda *a: {"enrich": {"closed_ids": []}, "h1b": {}})
    cfg = load_config()
    cb = cfg.sources.company_boards.model_copy(update={"greenhouse": ["tempus"], "lever": [], "ashby": [], "unresolved": ["x"]})
    wd = cfg.sources.workday.model_copy(update={"max_requests_per_minute": 120})
    cfg = cfg.model_copy(update={"sources": cfg.sources.model_copy(update={"company_boards": cb, "workday": wd})})
    db = tmp_path / "agent.db"
    init_db(db)
    return cfg, db


def test_full_run_dedups_across_sources(setup):
    cfg, db = setup
    with closing(connect(db)) as conn, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        s = pipeline.run_collect(conn, cfg, client, now=NOW)
        # 7 from the lists. Tempus on the board and the Morningstar intern on Workday are postings the
        # lists already have (same canonical URL), so only Workday's early-career analyst is new.
        assert s["total_unique"] == 8 and s["inserted"] == 8
        assert s["by_source"] == {"simplify_intern": 4, "simplify_newgrad": 3, "workday": 1}
        tempus = conn.execute("SELECT source, company FROM jobs WHERE company LIKE 'Tempus%'").fetchall()
        assert [(r["source"], r["company"]) for r in tempus] == [("simplify_intern", "Tempus AI")]
        # Workday postings take the company name the lists use for that site
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE source = 'workday' AND company = 'Morningstar'").fetchone()[0] == 1
        run = conn.execute("SELECT ok, summary FROM runs").fetchone()
        assert run["ok"] == 1 and '"total_unique": 8' in run["summary"]
        # first full run is the baseline (D26)
        assert s["full"] and s["baseline"] and s["new"] == 0


def test_baseline_then_new_then_closed(setup, monkeypatch):
    cfg, db = setup
    extra = {"on": False}
    base_handler = handler

    def with_extra(req):
        r = base_handler(req)
        if extra["on"] and "boards-api.greenhouse.io/v1/boards/tempus/" in str(req.url):
            return httpx.Response(200, json={"jobs": [{"title": "Data Engineer Intern", "company_name": "Tempus",
                                                       "absolute_url": "https://job-boards.greenhouse.io/tempus/jobs/999",
                                                       "location": {"name": "Chicago, IL"}}]})
        return r

    with closing(connect(db)) as conn, httpx.Client(transport=httpx.MockTransport(with_extra)) as client:
        s1 = pipeline.run_collect(conn, cfg, client, now=NOW)
        extra["on"] = True
        s2 = pipeline.run_collect(conn, cfg, client, now=NOW + timedelta(days=1))
        assert s1["baseline"] and not s2["baseline"]
        assert s2["new"] == 1 and s2["inserted"] == 1
        new_title = conn.execute("SELECT title FROM jobs WHERE id = ?", (s2["new_ids"][0],)).fetchone()[0]
        assert new_title == "Data Engineer Intern"
        # the Tempus Data Scientist posting itself is now missing from the board but still in the lists,
        # so nothing closes; then the new job disappears for 3 full runs -> closed
        extra["on"] = False
        closed = [pipeline.run_collect(conn, cfg, client, now=NOW + timedelta(days=d))["closed"] for d in (2, 3, 4)]
        assert closed == [0, 0, 1]
        # partial runs never close anything or count as full
        sp = pipeline.run_collect(conn, cfg, client, now=NOW + timedelta(days=9), sources=("lists",))
        assert not sp["full"] and sp["closed"] == 0


def test_unresolved_slugs_retried_weekly(setup):
    cfg, db = setup
    with closing(connect(db)) as conn, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        s1 = pipeline.run_collect(conn, cfg, client, now=NOW, sources=("boards",))
        s2 = pipeline.run_collect(conn, cfg, client, now=NOW + timedelta(days=1), sources=("boards",))
        s3 = pipeline.run_collect(conn, cfg, client, now=NOW + timedelta(days=7), sources=("boards",))
    assert [s["sources"]["boards"]["unresolved_checked"] for s in (s1, s2, s3)] == [True, False, True]


def test_failed_run_is_recorded(setup, monkeypatch):
    cfg, db = setup
    monkeypatch.setattr(pipeline, "upsert_jobs", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
    with closing(connect(db)) as conn, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError):
            pipeline.run_collect(conn, cfg, client, now=NOW, sources=("lists",))
        run = conn.execute("SELECT ok, error FROM runs").fetchone()
        assert run["ok"] == 0 and "disk full" in run["error"]


def test_new_job_found_closed_by_enrich_is_not_new(setup, monkeypatch):
    cfg, db = setup

    def with_extra(req):
        if "boards-api.greenhouse.io/v1/boards/tempus/" in str(req.url):
            return httpx.Response(200, json={"jobs": [{"title": "Data Engineer Intern", "company_name": "Tempus",
                                                       "absolute_url": "https://job-boards.greenhouse.io/tempus/jobs/999",
                                                       "location": {"name": "Chicago, IL"}}]})
        return handler(req)

    with closing(connect(db)) as conn, httpx.Client(transport=httpx.MockTransport(handler)) as client:
        pipeline.run_collect(conn, cfg, client, now=NOW)
    gone = []
    monkeypatch.setattr(pipeline, "enrich_and_h1b",
                        lambda conn, *a: {"enrich": {"closed_ids": gone[:]}, "h1b": {}})
    from collect.urls import job_id
    gone.append(job_id("https://boards.greenhouse.io/tempus/jobs/999"))
    with closing(connect(db)) as conn, httpx.Client(transport=httpx.MockTransport(with_extra)) as client:
        s = pipeline.run_collect(conn, cfg, client, now=NOW + timedelta(days=1))
    assert s["inserted"] == 1 and s["new"] == 0 and s["enrich"]["closed"] == 1
