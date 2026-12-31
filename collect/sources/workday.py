"""Workday career sites. Not an official API: the JSON endpoint the career site itself calls.

Sites are discovered from myworkdayjobs.com links already seen (GitHub lists, earlier runs) plus
`extra_sites`. Each site is searched with every enabled direction's `search_queries`.
Rate limit (D29, D88): per site at most `max_requests_per_minute`; many companies share one Workday
server (wd1, wd5 ... in the address), so all requests to one server together stay under
`max_requests_per_minute_per_server`. Sites on one server are searched one after another; up to
`max_parallel_servers` servers at once.
A failing site is skipped; it never stops the other sources. A site that blocked us (rate limit, human
check, server error) keeps its jobs open for the day instead of making them look closed (D88).
"""
from __future__ import annotations

import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Callable

import httpx

from agent.config import AppConfig
from collect.filters import JobTypeRules, TitleRules
from collect.models import Job
from collect.sources.boards import Posting, screen

def site_key(host: str, site: str) -> str:
    return f"{host}/{site}"


SERVER = re.compile(r"(?:^|\.)(wd\d+)\.myworkday", re.I)


def server_of(host: str) -> str:
    """The Workday server a career site runs on: 'adobe.wd5.myworkdayjobs.com' -> 'wd5'."""
    m = SERVER.search(host)
    return m.group(1).lower() if m else host.lower()


def url_location(url: str | None) -> str:
    """The place in a Workday job address: '.../job/Vietnam-Hanoi/KHAI-...' -> 'Vietnam Hanoi'. Listings with
    several locations give none, but the address still names the first (NVIDIA, 2026-12-27)."""
    import re as _re
    from urllib.parse import unquote
    m = _re.search(r"myworkdayjobs\.com/(?:[^/]+/)*job/([^/]+)/", url or "", _re.I)
    return _re.sub(r"[-_]+", " ", unquote(m.group(1))).strip() if m else ""


class ServerPacer:
    """At most `per_minute` requests to one Workday server, counting every site on it (D88). Thread-safe."""

    def __init__(self, per_minute: float, sleep: Callable[[float], None] | None = None,
                 clock: Callable[[], float] | None = None):
        self.gap = 60.0 / per_minute
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic

    def wait(self, host: str) -> None:
        key = server_of(host)
        with self._lock:
            now = self._clock()
            at = max(now, self._next.get(key, now))
            self._next[key] = at + self.gap
        if at > now:
            self._sleep(at - now)


def posted_on(text: str | None, now: datetime) -> datetime | None:
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago' -> datetime."""
    t = (text or "").lower()
    if "today" in t:
        return now
    if "yesterday" in t:
        return now - timedelta(days=1)
    m = re.search(r"(\d+)\+?\s*days?", t)
    return now - timedelta(days=int(m.group(1))) if m else None


GONE = {404, 410}                     # the site itself is gone: its jobs may close as usual
BACKOFF_SECONDS = 60.0                # Workday asked us to slow down (429): wait once, then try again (D88)


def search_site(client: httpx.Client, host: str, site: str, queries: list[str], min_interval: float,
                sleep: Callable[[float], None] | None = None,
                pacer: ServerPacer | None = None) -> tuple[list[dict], int, bool, bool]:
    """Run every query on one site. Returns (postings, requests made, site answered, blocked).

    Blocked: some query got no real answer (rate limited, a human check, a server error, no connection).
    Then the postings are incomplete, and what was not found today must not look closed (D88).
    A site that answers 404/410 is gone, not blocked."""
    sleep = sleep or time.sleep
    tenant = host.split(".")[0]
    url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    found: dict[str, dict] = {}
    requests_made, answered, blocked = 0, False, False
    for i, q in enumerate(queries):
        if i:
            sleep(min_interval)
        r = None
        for attempt in range(2):
            requests_made += 1
            if pacer:
                pacer.wait(host)
            try:
                r = client.post(url, json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q},
                                headers={"Accept": "application/json"})
            except httpx.HTTPError:
                r = None
            if r is not None and r.status_code == 429 and attempt == 0:
                sleep(BACKOFF_SECONDS)
                continue
            break
        if r is None or r.status_code != 200:
            blocked = r is None or r.status_code not in GONE
            break                       # site gone or blocking us: don't keep hitting it
        try:
            rows = r.json().get("jobPostings") or []
        except ValueError:
            blocked = True              # a human check page instead of JSON
            break
        answered = True
        for x in rows:
            if x.get("externalPath"):
                found[x["externalPath"]] = x
    return list(found.values()), requests_made, answered, blocked


def collect(cfg: AppConfig, client: httpx.Client, now: datetime, sites: set[tuple[str, str]],
            names: dict[tuple[str, str], str], sleep: Callable[[float], None] | None = None,
            progress: Callable[[int, int], None] | None = None,
            watch: Callable[..., None] | None = None) -> tuple[list[Job], dict]:
    """`watch(event, server, name, ...)` hears about each site as it starts and ends (live progress, D92)."""
    wd = cfg.sources.workday
    all_sites = set(sites) if wd.discover_from_github_lists else set()
    all_sites |= {(s.host.lower(), s.site) for s in wd.extra_sites}
    queries = []
    if wd.queries_from_directions:
        for d in cfg.directions.enabled():
            queries += [q for q in d.search_queries if q not in queries]
    if not all_sites or not queries:
        return [], {"sites": len(all_sites), "queries": len(queries), "kept": 0}

    min_interval = 60.0 / wd.max_requests_per_minute
    pacer = ServerPacer(wd.max_requests_per_minute_per_server, sleep)
    done, lock = [0], threading.Lock()
    by_server: dict[str, list[tuple[str, str]]] = {}
    for hs in sorted(all_sites):
        by_server.setdefault(server_of(hs[0]), []).append(hs)

    def work(group: list[tuple[str, str]]):        # one server's sites, one after another (D88)
        out = []
        for hs in group:
            server = server_of(hs[0])
            name = names.get(("workday", site_key(*hs))) or hs[0].split(".")[0]
            if watch:
                watch("start", server, name)
            res = search_site(client, hs[0], hs[1], queries, min_interval, sleep, pacer)
            out.append((hs, res))
            with lock:
                done[0] += 1
                if progress:
                    progress(done[0], len(all_sites))
                if watch:
                    watch("done", server, name, done=done[0], total=len(all_sites), rows=len(res[0]), blocked=bool(res[3]))
        return out

    groups = sorted(by_server.values(), key=len, reverse=True)   # the busiest servers take longest: start them first
    with ThreadPoolExecutor(wd.max_parallel_servers) as ex:
        results = [r for part in ex.map(work, groups) for r in part]

    postings, requests_made, answered, blocked = [], 0, 0, []
    for (host, site), (rows, n, ok, stopped) in results:
        requests_made += n
        answered += ok
        if stopped:
            blocked.append(site_key(host, site))
        for x in rows:
            loc = x.get("locationsText") or ""
            posted = posted_on(x.get("postedOn"), now)
            postings.append(Posting(
                ats="workday", slug=site_key(host, site), company=None, title=x.get("title", ""),
                url=f"https://{host}/{site}{x['externalPath']}",
                locations=[loc] if loc and "locations" not in loc.lower() else [],   # "3 Locations" says nothing
                posted=posted.isoformat() if posted else None,
            ))
    jobs, stats = screen(postings, cfg, TitleRules.from_config(cfg), JobTypeRules.from_config(cfg), names, now)
    return jobs, {**dict(stats), "sites": len(all_sites), "sites_answered": answered,
                  "sites_blocked": blocked, "queries": len(queries), "requests": requests_made}
