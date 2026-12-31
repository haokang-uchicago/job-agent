import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from agent.config import load_config
from collect.sources import workday

FIX = Path(__file__).parent / "fixtures" / "boards"
NOW = datetime.fromtimestamp(1794100000, ZoneInfo("America/Chicago"))
SITE = ("morningstar.wd5.myworkdayjobs.com", "Americas")


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def test_posted_on():
    assert workday.posted_on("Posted Today", NOW) == NOW
    assert workday.posted_on("Posted Yesterday", NOW) == NOW - timedelta(days=1)
    assert workday.posted_on("Posted 30+ Days Ago", NOW) == NOW - timedelta(days=30)
    assert workday.posted_on("", NOW) is None


def test_search_site_rate_limited():
    calls, sleeps = [], []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(json.loads(req.content)["searchText"])
        assert req.url.path == "/wday/cxs/morningstar/Americas/jobs"
        return httpx.Response(200, content=(FIX / "workday_search.json").read_bytes())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    rows, n, ok, blocked = workday.search_site(client, *SITE, ["a", "b", "c"], min_interval=2.0, sleep=sleeps.append)
    assert calls == ["a", "b", "c"] and n == 3 and ok and not blocked
    assert sleeps == [2.0, 2.0]               # 30 requests/minute per site (D29)
    assert len(rows) == 4                     # same postings across queries collapse


def test_search_site_stops_on_error():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(403)

    rows, n, ok, blocked = workday.search_site(httpx.Client(transport=httpx.MockTransport(handler)), *SITE,
                                               ["a", "b", "c"], 2.0, sleep=lambda s: None)
    assert rows == [] and n == 1 and not ok and len(calls) == 1 and blocked     # 403: blocking us, not gone


def test_a_gone_site_is_not_blocked():
    rows, n, ok, blocked = workday.search_site(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))),
                                               *SITE, ["a", "b"], 2.0, sleep=lambda s: None)
    assert not ok and not blocked and n == 1


def test_a_rate_limit_waits_once_then_tries_again():
    answers, sleeps = [429, 200, 200], []
    body = (FIX / "workday_search.json").read_bytes()
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(answers.pop(0), content=body)))
    rows, n, ok, blocked = workday.search_site(client, *SITE, ["a", "b"], 2.0, sleep=sleeps.append)
    assert ok and not blocked and n == 3 and sleeps == [workday.BACKOFF_SECONDS, 2.0] and len(rows) == 4


def test_a_rate_limit_twice_or_a_check_page_mid_way_counts_as_blocked():
    body = (FIX / "workday_search.json").read_bytes()
    answers = [200, 429, 429]
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(answers.pop(0), content=body)))
    rows, n, ok, blocked = workday.search_site(client, *SITE, ["a", "b", "c"], 2.0, sleep=lambda s: None)
    assert ok and blocked and len(rows) == 4 and n == 3          # what was found still counts
    page = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>Security Check</html>")))
    assert workday.search_site(page, *SITE, ["a"], 2.0, sleep=lambda s: None)[3]


def test_collect_reports_blocked_sites(cfg):
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(429)))
    jobs, rep = workday.collect(cfg, client, NOW, {SITE}, {}, sleep=lambda s: None)
    assert jobs == [] and rep["sites_blocked"] == ["morningstar.wd5.myworkdayjobs.com/Americas"]


def test_collect_filters(cfg):
    client = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, content=(FIX / "workday_search.json").read_bytes())))
    names = {("workday", "morningstar.wd5.myworkdayjobs.com/Americas"): "Morningstar"}
    jobs, rep = workday.collect(cfg, client, NOW, {SITE}, names, sleep=lambda s: None)
    got = {(j.company, j.title, j.job_type) for j in jobs}
    assert got == {("Morningstar", "Data Engineering Intern", "intern"),
                   ("Morningstar", "Data Analyst, Early Career", "new_grad")}
    assert rep["drop_not_entry_level"] == 1 and rep["drop_non_us"] == 1   # "Senior Data Engineer" has no entry-level keyword
    assert rep["sites"] == 1 and rep["sites_answered"] == 1
    assert rep["requests"] == rep["queries"] == 14     # every enabled direction's search_queries, deduplicated
    de = next(j for j in jobs if j.job_type == "intern")
    assert de.url == "https://morningstar.wd5.myworkdayjobs.com/Americas/job/Chicago/Data-Engineering-Intern_R123"
    assert de.locations == ["Chicago, IL"] and de.posted_at.startswith("2026-11-0")
    ea = next(j for j in jobs if j.job_type == "new_grad")
    assert ea.locations == []                          # "2 Locations" carries no place


def test_no_sites_no_requests(cfg):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail("no request expected")))
    jobs, rep = workday.collect(cfg, client, NOW, set(), {}, sleep=lambda s: None)
    assert jobs == [] and rep["kept"] == 0


def test_server_of():
    assert workday.server_of("adobe.wd5.myworkdayjobs.com") == "wd5"
    assert workday.server_of("x.WD1.myworkdaysite.com") == "wd1"
    assert workday.server_of("wd3.myworkdaysite.com") == "wd3"


def test_the_pacer_counts_every_site_on_one_server():
    clock, slept = [0.0], []
    pacer = workday.ServerPacer(20, sleep=slept.append, clock=lambda: clock[0])     # one request per 3 s per server
    pacer.wait("a.wd1.myworkdayjobs.com")
    pacer.wait("b.wd1.myworkdayjobs.com")            # another company, same server: waits
    pacer.wait("c.wd5.myworkdayjobs.com")            # a different server: no wait
    pacer.wait("a.wd1.myworkdayjobs.com")
    assert slept == [3.0, 6.0]


def test_collect_searches_one_servers_sites_one_after_another(cfg):
    import threading, time as _t
    busy, worst, lock = {}, {}, threading.Lock()

    def handler(request):
        server = workday.server_of(request.url.host)
        with lock:
            busy[server] = busy.get(server, 0) + 1
            worst[server] = max(worst.get(server, 0), busy[server])
        _t.sleep(0.02)
        with lock:
            busy[server] -= 1
        return httpx.Response(200, json={"jobPostings": []})

    sites = {(f"c{i}.wd1.myworkdayjobs.com", "jobs") for i in range(4)} | {(f"d{i}.wd5.myworkdayjobs.com", "jobs") for i in range(4)}
    jobs, rep = workday.collect(cfg, httpx.Client(transport=httpx.MockTransport(handler)), NOW, sites, {}, sleep=lambda s: None)
    assert rep["sites_answered"] == 8
    assert worst == {"wd1": 1, "wd5": 1}


def test_collect_tells_the_watcher_about_each_site(cfg):
    """Live progress on the Today page (D92): each site as it starts and ends, by its server."""
    client = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, content=(FIX / "workday_search.json").read_bytes())))
    names = {("workday", "morningstar.wd5.myworkdayjobs.com/Americas"): "Morningstar"}
    heard = []
    workday.collect(cfg, client, NOW, {SITE}, names, sleep=lambda s: None, watch=lambda *a, **k: heard.append((a, k)))
    assert heard[0] == (("start", "wd5", "Morningstar"), {})
    (event, server, name), k = heard[-1]
    assert (event, server, name) == ("done", "wd5", "Morningstar")
    assert k["done"] == 1 and k["total"] == 1 and k["rows"] > 0 and k["blocked"] is False
