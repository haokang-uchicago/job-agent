import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from collect import h1b
from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db

FIX = Path(__file__).parent / "fixtures" / "enrich"
NOW = datetime(2026, 11, 8, 7, 0, tzinfo=ZoneInfo("America/Chicago"))
PAGE = (FIX / "h1bdata_databricks_2024.html").read_text()      # real page, trimmed to 10 rows
EMPTY = PAGE.split("<tbody>")[0] + "<tbody></tbody></table></body></html>"


@pytest.mark.parametrize("company,names", [
    ("Capital One Financial Corp.", ["Capital One", "CapitalOne"]),
    ("The Walt Disney Company", ["Walt Disney", "WaltDisney"]),
    ("Procter & Gamble", ["Procter"]),
    ("JP Morgan Chase", ["JP Morgan", "JPMorgan"]),
    ("3M", ["3M"]),
    ("T-Mobile", ["T Mobile", "TMobile", "T-Mobile"]),
])
def test_query_names(company, names):
    assert h1b.query_names(company) == names


def test_parse_rows_and_families():
    rows = h1b.parse_rows(PAGE)
    assert len(rows) == 10 and rows[0][0] == "DATABRICKS INC"
    assert "ASSOCIATE II, STRATEGY & EXECUTION" in {r[1] for r in rows}         # entities decoded
    assert h1b.family("ASSOCIATE PRODUCT MANAGER") == "Product Manager"
    assert h1b.family("DIRECTOR, DATA SCIENCE") == "Data Scientist"
    assert h1b.family("SOLUTIONS ARCHITECT") is None
    assert h1b.parse_rows(EMPTY) == []


def _client(log=None, fail=False, pages=None):
    pages = pages or {"Databricks": PAGE}

    def handler(req):
        if log is not None:
            log.append(dict(req.url.params))
        if fail:
            return httpx.Response(503)
        return httpx.Response(200, text=pages.get(req.url.params["em"], EMPTY))
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_lookup_counts_all_and_relevant_filings():
    log = []
    rec = h1b.lookup(_client(log), "Databricks", [2025, 2024], NOW, sleep=lambda s: None)
    assert [(x["em"], x["year"], x["job"]) for x in log] == [("Databricks", "2025", ""), ("Databricks", "2024", "")]
    assert rec["ok"] and rec["total"] == 20 and rec["filings"] == 12      # same page served for both years
    assert set(rec["by_family"]) == {"Product Manager", "Data Scientist"}
    assert rec["method"] == h1b.METHOD and rec["checked_at"] == "2026-11-08"


def test_lookup_tries_joined_name_when_first_finds_nothing():
    log = []
    page = PAGE.replace("DATABRICKS INC", "JPMORGAN CHASE &amp; CO")
    rec = h1b.lookup(_client(log, pages={"JPMorgan": page}), "JP Morgan Chase", [2025], NOW, sleep=lambda s: None)
    assert [x["em"] for x in log] == ["JP Morgan", "JPMorgan"]
    assert rec["query_name"] == "JPMorgan" and rec["total"] == 10


@pytest.fixture
def conn(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        jobs = [Job(source="simplify_newgrad", company=co, title="Data Scientist", url=f"https://boards.greenhouse.io/x/jobs/{i}",
                    job_type="new_grad", direction="DS") for i, co in enumerate(["Databricks", "Acme"])]
        upsert_jobs(c, jobs, NOW.isoformat(timespec="seconds"))
        yield c


def test_update_only_looks_up_missing_or_outdated(conn, tmp_path):
    cache, log = tmp_path / "cache" / "h1b.json", []
    # Acme cached with the current method; an old-format record for Databricks is looked up again
    h1b.save_cache(cache, {"ACME": {"query_name": "Acme", "total": 3, "filings": 0, "by_family": {}, "titles": [],
                                    "employers_matched": [], "checked_at": "2026-11-01", "ok": True, "method": h1b.METHOD},
                           "Databricks": {"query_name": "Databricks", "filings": 0, "ok": True}})
    rep = h1b.update_h1b(conn, _client(log), NOW, cache, sleep=lambda s: None)
    assert rep == {"companies": 2, "looked_up": 1, "stopped_early": False, "failed": 0, "sponsors": 2, "with_filings": 1}
    assert {x["em"] for x in log} == {"Databricks"}
    rows = dict(conn.execute("SELECT company, h1b_summary FROM jobs").fetchall())
    assert json.loads(rows["Acme"]) == {"total": 3, "filings": 0, "by_family": {}, "checked_at": "2026-11-01"}
    assert json.loads(rows["Databricks"])["filings"] == 12
    log.clear()
    assert h1b.update_h1b(conn, _client(log), NOW, cache, sleep=lambda s: None)["looked_up"] == 0 and log == []


def test_site_down_stops_early_and_retries_later(conn, tmp_path):
    cache = tmp_path / "h1b.json"
    rep = h1b.update_h1b(conn, _client(fail=True), NOW, cache, sleep=lambda s: None)
    assert rep["failed"] == 2 and rep["stopped_early"]
    assert conn.execute("SELECT COUNT(*) FROM jobs WHERE h1b_summary IS NOT NULL").fetchone()[0] == 0   # unknown, not "0 filings"
    rep = h1b.update_h1b(conn, _client(), NOW, cache, sleep=lambda s: None)
    assert rep["looked_up"] == 2 and rep["failed"] == 0
