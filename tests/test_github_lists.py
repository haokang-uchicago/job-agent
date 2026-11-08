import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from agent.config import load_config
from collect.filters import TitleRules
from collect.models import Job
from collect.sources import github_lists as gl

FIX = Path(__file__).parent / "fixtures" / "github_lists"
NOW = datetime.fromtimestamp(1794100000, ZoneInfo("America/Chicago"))


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def _parse(cfg, fixture, list_name):
    lst = next(x for x in cfg.sources.github_lists if x.name == list_name)
    items = json.loads((FIX / fixture).read_text(encoding="utf-8"))
    return gl.parse_listings(items, lst, cfg, TitleRules.from_config(cfg), NOW)


def test_intern_list_filters(cfg):
    jobs, stats = _parse(cfg, "simplify_intern_sample.json", "simplify_intern")
    by_company = {j.company: j for j in jobs}
    # kept: Tempus (two URLs for one posting -> one job), Morningstar, Defense Co, Shop Co
    assert set(by_company) == {"Tempus AI", "Morningstar", "Defense Co", "Shop Co"}
    assert by_company["Tempus AI"].direction == "DS"
    assert by_company["Tempus AI"].sponsorship_flag == "offers"
    assert by_company["Morningstar"].direction == "DE"
    assert by_company["Defense Co"].sponsorship_flag == "citizenship_required"   # D23: kept, flagged
    assert by_company["Shop Co"].sponsorship_flag == "explicitly_no"            # D24: interns kept
    assert stats["drop_term"] == 1 and stats["drop_non_us"] == 1 and stats["drop_phd_only"] == 1
    assert stats["drop_other_field"] == 1 and stats["drop_staffing_agency"] == 1 and stats["drop_no_direction"] == 1
    assert stats["active"] == 11


def test_newgrad_list_filters(cfg):
    jobs, stats = _parse(cfg, "simplify_newgrad_sample.json", "simplify_newgrad")
    titles = {j.title for j in jobs}
    assert titles == {"AI Engineer, New Grad 2027", "Associate Product Manager", "Data Analyst, Rotational Leadership Program"}
    assert stats["drop_too_old"] == 1 and stats["drop_senior"] == 1
    assert stats["drop_no_sponsorship"] == 1      # D8 applies to full-time
    assert all(j.job_type == "new_grad" for j in jobs)


def test_posted_at_is_iso_in_local_tz(cfg):
    jobs, _ = _parse(cfg, "simplify_newgrad_sample.json", "simplify_newgrad")
    assert jobs[0].posted_at.startswith("2026-11-0") and jobs[0].posted_at.endswith("-06:00")


def test_vanshb03_season_field(cfg):
    lst = next(x for x in cfg.sources.github_lists if x.name == "vanshb03_intern")
    base = {"company_name": "Acme", "title": "Data Analytics Intern", "active": True, "is_visible": True,
            "date_posted": 1794000000, "locations": ["Indianapolis, IN"], "sponsorship": "Other"}
    items = [{**base, "season": "Summer", "url": "https://go.vansh.nyc/a"},
             {**base, "season": "Winter", "url": "https://go.vansh.nyc/b"}]
    jobs, stats = gl.parse_listings(items, lst, cfg, TitleRules.from_config(cfg), NOW)
    assert [j.url for j in jobs] == ["https://go.vansh.nyc/a"] and stats["drop_term"] == 1


def test_resolve_shortlinks(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/ok":
            return httpx.Response(302, headers={"location": "https://careers-x.icims.com/jobs/1/data-intern/job?mobile=true"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    mk = lambda u: Job(source="vanshb03_intern", company="A", title="Data Intern", url=u, job_type="intern", direction="DA")  # noqa: E731
    cache = tmp_path / "shortlinks.json"
    jobs, unresolved = gl.resolve_shortlinks([mk("https://go.vansh.nyc/ok"), mk("https://go.vansh.nyc/dead")], client, cache)
    assert unresolved == 1
    assert [j.url for j in jobs] == ["https://careers-x.icims.com/jobs/1/job"]
    assert json.loads(cache.read_text())["https://go.vansh.nyc/ok"] == "https://careers-x.icims.com/jobs/1/job"

    # second run: served from cache, no HTTP needed
    offline = httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail("should use cache")))
    jobs, _ = gl.resolve_shortlinks([mk("https://go.vansh.nyc/ok")], offline, cache)
    assert jobs[0].url == "https://careers-x.icims.com/jobs/1/job"


def test_collect_reports_failing_list(cfg, tmp_path):
    def handler(req):
        if "vanshb03" in req.url.path:
            return httpx.Response(500)
        name = "simplify_intern_sample.json" if "Internships" in req.url.path else "simplify_newgrad_sample.json"
        return httpx.Response(200, content=(FIX / name).read_bytes())

    jobs, report, disc = gl.collect(cfg, httpx.Client(transport=httpx.MockTransport(handler)), NOW, tmp_path)
    assert "error" in report["vanshb03_intern"]
    # company names and Workday sites are learned from every active item
    assert disc["names"][("greenhouse", "tempus")] == "Tempus AI"
    assert ("morningstar.wd5.myworkdayjobs.com", "Americas") in disc["workday_sites"]
    assert report["simplify_intern"]["kept"] == 4 and report["simplify_newgrad"]["kept"] == 3
    assert len(jobs) == 7
