"""Enrich (DESIGN 7.1 step 5): check each posting is still open, fetch the full JD and pay.

Only jobs that have not been checked yet are fetched (one cache record per job in
data/cache/jd/<id>.json), plus jobs that were found closed but showed up again in a list.
Network errors leave no record, so the job is retried on the next run.

Public endpoints, no login:
  Greenhouse       boards-api.greenhouse.io/v1/boards/<slug>/jobs/<id>?pay_transparency=true
  Lever            api.lever.co/v0/postings/<slug>/<id>
  Ashby            api.ashbyhq.com/posting-api/job-board/<slug>?includeCompensation=true (whole board, cached per run)
  Workday          <host>/wday/cxs/<tenant>/<site>/job/<path>
  SmartRecruiters  api.smartrecruiters.com/v1/companies/<company>/postings/<id>
  company page     with ?gh_jid=<id>: the Greenhouse job API under the board names the page and company
                   suggest (the page itself is mostly menus; its JD sits in an iframe)
  anything else    plain GET of the posting page

Posting text is data only: it is stored and pattern-matched, never followed as instructions.
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

import httpx

from collect.urls import board_guesses

MAX_TEXT = 30_000
CLOSED = re.compile(
    r"(no longer accepting|no longer available|position has been filled|job (posting )?(is )?(not found|closed|expired)|"
    r"this job has expired|the job you are looking for (is no longer|no longer|has been|could not|cannot|was not)|page not found|job is no longer|requisition is closed|posting has closed)",
    re.I,
)


@dataclass
class Detail:
    status: str                    # live | closed | unknown (page loads, can't tell) | error (retry later)
    http: int | None = None
    text: str = ""
    pay: dict | None = None        # {"min", "max", "unit": hour|week|month|year, "currency", "src"}
    posted: str | None = None
    gh_board: str | None = None    # company page with gh_jid: the Greenhouse board found for it


# ---------------------------------------------------------------- text helpers

def strip_html(h: str | None) -> str:
    h = html.unescape(h or "")                     # Greenhouse double-escapes its HTML
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>|</h\d>", "\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    h = html.unescape(h)
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"\n\s*\n+", "\n", h)).strip()


def _unit(raw: str | None, hi: float) -> str:
    r = (raw or "").lower()
    if "hour" in r or r in ("hr", "hourly"):
        return "hour"
    if "week" in r:
        return "week"
    if "month" in r:
        return "month"
    if "year" in r or "annual" in r or "salary" in r:
        return "year"
    return "hour" if hi < 300 else "month" if hi < 20_000 else "year"


NUM = r"\$\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?([kK])?"
RANGE = re.compile(NUM + r"\s*(?:-|–|—|to|and)\s*(?:USD\s*)?" + NUM, re.I)
SINGLE = re.compile(NUM + r"(?:\s*(?:/|per)\s*(hour|hr|year|yr|annum|month|week))", re.I)
PAYCTX = re.compile(r"(pay|salary|compensation|base|wage|range|hourly|rate|annual|stipend|earn)", re.I)
NOT_PAY = re.compile(r"(bonus|relocation|sign[- ]on|401|equity grant|tuition|reimburse|stipend for (housing|equipment))", re.I)


def _num(v: str, k: str | None) -> float:
    x = float(v.replace(",", ""))
    return x * 1000 if k else x


def _sane_unit(unit: str, hi: float) -> str:
    """The size of the number beats nearby words ("annual bonus" next to an hourly rate)."""
    if hi < 300:
        return "hour"
    if hi >= 20_000:
        return "year"
    return unit if unit in ("week", "month") else "week" if hi < 1000 else "month"


def find_pay(text: str) -> dict | None:
    """First salary range in the text that sits next to pay words."""
    text = text or ""
    for m in RANGE.finditer(text):
        lo, hi = sorted((_num(m.group(1), m.group(2)), _num(m.group(3), m.group(4))))
        if hi <= 0 or hi > 2_000_000 or lo < 7:
            continue
        ctx = text[max(0, m.start() - 160): m.end() + 60]
        if not PAYCTX.search(ctx) or NOT_PAY.search(text[max(0, m.start() - 60): m.start()]):
            continue
        unit_ctx = re.search(r"(per|/)\s*(hour|hr|week|month|year|annum)|hourly|weekly|monthly|annual", text[m.start(): m.end() + 30], re.I)
        unit = _sane_unit(_unit(unit_ctx.group(0) if unit_ctx else None, hi), hi)
        return {"min": lo, "max": hi, "unit": unit, "currency": "USD", "src": "text"}
    for m in SINGLE.finditer(text):
        v = _num(m.group(1), m.group(2))
        before = text[max(0, m.start() - 60): m.start()]
        if v < 7 or NOT_PAY.search(before) or not PAYCTX.search(text[max(0, m.start() - 160): m.end()]):
            continue
        return {"min": v, "max": v, "unit": _sane_unit(_unit(m.group(3), v), v), "currency": "USD", "src": "text"}
    return None


def _structured_pay(lo, hi, unit_raw: str | None, currency: str | None) -> dict | None:
    if not hi or hi < 7:                     # placeholders like $1
        return None
    lo = lo or hi
    return {"min": lo, "max": hi, "unit": _sane_unit(_unit(unit_raw, hi), hi), "currency": currency or "USD", "src": "structured"}


# ---------------------------------------------------------------- sponsorship language

SP_NEG = re.compile(
    r"(without (the need for |requiring )?(current or future |future )?(visa |employer |company |immigration )?sponsorship|"
    r"(not|unable to|will not|won't|cannot|can't|do not|does not|are not|is not) (be )?(able to )?(provide|offer|sponsor|support)[^.]{0,40}(visa|sponsor|h-?1b|immigration)|"
    r"no (visa |h-?1b |immigration )?sponsorship|sponsorship[^.]{0,40}?(is )?(not available|not provided|not offered|unavailable)|"
    r"sponsorship( is)?( available)?\s*[:?]\s*no\b|not eligible for (visa )?sponsorship|"
    r"must (be|have) (authorized|legally authorized|eligible) to work[^.]{0,80}without|"
    r"(not|never) require[^.]{0,40}(sponsorship|visa)|work authorized individuals only)",
    re.I,
)
SP_POS = re.compile(
    r"((visa|h-?1b|immigration) sponsorship (is |may be )?(available|provided|offered|supported)(?!\s*[:?]?\s*no\b)|"
    r"(?<!not )(will|may|can|(?<!un)able to) (consider )?sponsor|we sponsor|open to sponsoring|"
    r"sponsorship available(?!\s*[:?]?\s*no\b)|visa sponsorship\s*:\s*yes|"
    r"\b(opt|cpt)\b[^.]{0,20}(welcome|encouraged)|international students (are )?(welcome|encouraged|eligible))",
    re.I,
)
CITIZEN = re.compile(
    r"(\bu\.?s\.? citizen(ship)? (is )?(required|only)(?!\s*:\s*no)|must be a u\.?s\.? citizen|"
    r"united states citizen(ship)? (is )?required(?!\s*:\s*no)|"
    r"(active|current|obtain|maintain|hold|possess)[^.]{0,30}(security clearance|secret clearance|ts/sci|top secret)|"
    r"(security|secret|ts/sci|top secret) clearance (is )?required|clearance level:|clearance to start|"
    r"\bitar\b|export control[^.]{0,60}u\.?s\.? person|"
    r"(citizens?|permanent residents?|green card holders?)\)?[^.]{0,20}\bonly\b)",
    re.I,
)
# strongest evidence wins when the list and the JD disagree
_FLAG_RANK = {None: 0, "none_stated": 0, "offers": 1, "explicitly_no": 2, "citizenship_required": 3}


def sponsorship_from_text(text: str) -> str | None:
    if not text:
        return None
    if CITIZEN.search(text):
        return "citizenship_required"
    neg, pos = SP_NEG.search(text), SP_POS.search(text)
    if neg and pos:                    # "we sponsor ... except ..." -> unclear, say nothing
        return None
    return "explicitly_no" if neg else "offers" if pos else None


def combine_flag(current: str | None, from_jd: str | None) -> str:
    return max((current or "none_stated", from_jd or "none_stated"), key=lambda f: _FLAG_RANK[f])


# ---------------------------------------------------------------- per-system parsers

def parse_greenhouse(d: dict) -> Detail:
    pay = None
    if pr := d.get("pay_input_ranges"):
        p = pr[0]
        pay = _structured_pay((p.get("min_cents") or 0) / 100, (p.get("max_cents") or 0) / 100, p.get("title"), p.get("currency_type"))
    return Detail("live", 200, strip_html(d.get("content")), pay, d.get("first_published") or d.get("updated_at"))


def parse_lever(d: dict) -> Detail:
    parts = [d.get("descriptionPlain") or ""]
    parts += [(x.get("text") or "") + "\n" + strip_html(x.get("content")) for x in d.get("lists") or []]
    parts.append(d.get("additionalPlain") or "")
    pay = None
    if sr := d.get("salaryRange"):
        pay = _structured_pay(sr.get("min"), sr.get("max"), sr.get("interval"), sr.get("currency"))
    posted = datetime.fromtimestamp(d["createdAt"] / 1000).astimezone().isoformat(timespec="seconds") if d.get("createdAt") else None
    return Detail("live", 200, "\n".join(p for p in parts if p).strip(), pay, posted)


def parse_ashby_job(x: dict) -> Detail:
    pay = None
    for c in (x.get("compensation") or {}).get("summaryComponents") or []:
        if c.get("compensationType") in ("Salary", "Hourly"):
            pay = _structured_pay(c.get("minValue"), c.get("maxValue"), c.get("interval"), c.get("currencyCode"))
            break
    return Detail("live", 200, x.get("descriptionPlain") or strip_html(x.get("descriptionHtml")), pay, x.get("publishedAt"))


def parse_workday(d: dict) -> Detail:
    info = d.get("jobPostingInfo") or {}
    live = info.get("canApply", True)
    return Detail("live" if live else "closed", 200, strip_html(info.get("jobDescription")), None, info.get("startDate"))


def parse_smartrecruiters(d: dict) -> Detail:
    secs = (d.get("jobAd") or {}).get("sections") or {}
    text = "\n".join(strip_html((secs.get(k) or {}).get("text")) for k in
                     ("companyDescription", "jobDescription", "qualifications", "additionalInformation"))
    return Detail("live" if d.get("active", True) else "closed", 200, text.strip(), None, d.get("releasedDate"))


# ---------------------------------------------------------------- fetching

class HostLimiter:
    """Minimum gap between requests to the same host (Workday: per server, D88; others: polite default)."""

    def __init__(self, workday_interval: float, default_interval: float = 0.5, sleep: Callable[[float], None] | None = None):
        self._wd, self._df = workday_interval, default_interval
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()
        self._sleep = sleep or time.sleep

    def wait(self, host: str) -> None:
        gap = self._wd if "myworkday" in host else self._df
        if "myworkday" in host:                   # companies on one Workday server share its pace (D88)
            from collect.sources.workday import server_of
            host = server_of(host)
        with self._lock:
            now = time.monotonic()
            at = max(now, self._next.get(host, 0.0))
            self._next[host] = at + gap
        if at > now:
            self._sleep(at - now)


GH = re.compile(r"https?://boards(?:\.eu)?\.greenhouse\.io/([^/?#]+)/jobs/(\d+)")
LEVER = re.compile(r"https?://jobs\.lever\.co/([^/?#]+)/([0-9a-f-]{36})")
ASHBY = re.compile(r"https?://jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})")
WORKDAY = re.compile(r"https://([^/]+\.myworkday(?:jobs|site)\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/([^?#]+)")
SMARTR = re.compile(r"https?://jobs\.smartrecruiters\.com/([^/]+)/(\d+)")
GH_COMPANY_PAGE = re.compile(r"[?&]gh_jid=\d+")      # checked after the Greenhouse hosts above
GH_TRY = 2        # how company pages with gh_jid are read; records from an older way are read again
GH_BOARD_ON_PAGE = re.compile(r"greenhouse\.io/(?:embed/job_(?:board|app)(?:/js)?\?(?:[^\"'\s]*&)?for=|v1/boards/)([A-Za-z0-9_-]+)")


class Fetcher:
    def __init__(self, client: httpx.Client, limiter: HostLimiter):
        self.client, self.limiter = client, limiter
        self._ashby: dict[str, dict | None] = {}
        self._ashby_lock = threading.Lock()

    def _get(self, url: str, **kw) -> httpx.Response:
        self.limiter.wait(urlsplit(url).netloc)
        return self.client.get(url, follow_redirects=True, **kw)

    def _api(self, url: str, parse: Callable[[dict], Detail]) -> Detail:
        r = self._get(url, headers={"Accept": "application/json"})
        if r.status_code == 200:
            return parse(r.json())
        if r.status_code in (404, 410):
            return Detail("closed", r.status_code)
        return Detail("error", r.status_code)

    def _ashby_board(self, slug: str) -> dict | None:
        with self._ashby_lock:
            if slug not in self._ashby:
                r = self._get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
                self._ashby[slug] = {x["id"]: x for x in r.json().get("jobs", [])} if r.status_code == 200 else None
            return self._ashby[slug]

    def fetch(self, url: str, company: str | None = None) -> Detail:
        try:
            d = self._fetch(url, company)
        except (httpx.HTTPError, ValueError) as e:
            return Detail("error", None, str(e)[:200])
        if d.status == "live" and CLOSED.search(d.text[:1500]):
            d.status = "closed"
        d.text = d.text[:MAX_TEXT]
        return d

    def _fetch(self, url: str, company: str | None = None) -> Detail:
        if m := GH.match(url):
            return self._api(f"https://boards-api.greenhouse.io/v1/boards/{m[1]}/jobs/{m[2]}?pay_transparency=true", parse_greenhouse)
        if m := LEVER.match(url):
            return self._api(f"https://api.lever.co/v0/postings/{m[1]}/{m[2]}", parse_lever)
        if m := ASHBY.match(url):
            board = self._ashby_board(m[1])
            if board is None:
                return Detail("error")
            return parse_ashby_job(board[m[2]]) if m[2] in board else Detail("closed", 200)
        if m := WORKDAY.match(url):
            host, site, path = m.groups()
            return self._api(f"https://{host}/wday/cxs/{host.split('.')[0]}/{site}/job/{path}", parse_workday)
        if m := SMARTR.match(url):
            return self._api(f"https://api.smartrecruiters.com/v1/companies/{m[1]}/postings/{m[2]}", parse_smartrecruiters)
        gh_jid = self._gh_jid(url)
        if gh_jid and (d := self._gh_job(gh_jid, board_guesses(url, company))) is not None:
            return d
        page = url + ("&" if "?" in url else "?") + "in_iframe=1" if "icims.com" in url else url   # iCIMS serves the JD in an iframe
        r = self._get(page, headers={"Accept": "text/html,application/xhtml+xml"})
        if r.status_code in (404, 410):
            return Detail("closed", r.status_code)
        if r.status_code != 200:
            return Detail("error", r.status_code)
        if gh_jid and (d := self._gh_job(gh_jid, GH_BOARD_ON_PAGE.findall(r.text))) is not None:
            return d                                  # the page names its Greenhouse board (embed script, links)
        text = strip_html(r.text)
        if CLOSED.search(text[:6000]):
            return Detail("closed", 200, text)
        # many career sites render with JavaScript: a page that loads is not proof the job is open
        return Detail("unknown", 200, text, find_pay(text))

    @staticmethod
    def _gh_jid(url: str) -> str | None:
        """The Greenhouse job id of a company page that embeds Greenhouse (?gh_jid=), else None."""
        if not GH_COMPANY_PAGE.search(url):
            return None
        jid = (parse_qs(urlsplit(url).query).get("gh_jid") or [""])[0]
        return jid if jid.isdigit() else None

    def _gh_job(self, jid: str, boards: list[str]) -> Detail | None:
        """The job from the Greenhouse API under the first board name that has it, or None. A 404 under
        a board name only means the name was wrong, so it never closes the job."""
        for slug in list(dict.fromkeys(b for b in boards if b))[:6]:
            r = self._get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{jid}?pay_transparency=true",
                          headers={"Accept": "application/json"})
            if r.status_code == 200:
                d = parse_greenhouse(r.json())
                d.gh_board = slug
                return d
        return None


# ---------------------------------------------------------------- the step

def _record_path(cache_dir: Path, job_id: str) -> Path:
    return cache_dir / f"{job_id}.json"


def candidates(conn: sqlite3.Connection, cache_dir: Path) -> list[sqlite3.Row]:
    """Open jobs never checked, plus open jobs whose last check said closed (they reappeared in a list), plus
    company pages with gh_jid that were read as a plain page before the Greenhouse API was tried for them."""
    out = []
    for row in conn.execute("SELECT id, url, company, sponsorship_flag FROM jobs WHERE is_open = 1 AND source != 'manual' ORDER BY first_seen, id"):
        p = _record_path(cache_dir, row["id"])
        rec = json.loads(p.read_text()) if p.exists() else None
        if (rec is None or rec.get("status") == "closed"
                or (GH_COMPANY_PAGE.search(row["url"]) and rec.get("gh_tried", 0) < GH_TRY)):   # read an older way
            out.append(row)
    return out


def enrich_jobs(conn: sqlite3.Connection, client: httpx.Client, now: datetime, cache_dir: Path,
                workday_interval: float, workers: int = 8, limiter: HostLimiter | None = None,
                progress: Callable[..., None] | None = None) -> dict:
    cache_dir.mkdir(parents=True, exist_ok=True)
    todo = candidates(conn, cache_dir)
    fetcher = Fetcher(client, limiter or HostLimiter(workday_interval))
    stats: Counter = Counter()
    closed_ids: list[str] = []
    now_iso = now.isoformat(timespec="seconds")
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(fetcher.fetch, row["url"], row["company"]): row for row in todo}
        for n, fut in enumerate(as_completed(futures), 1):
            row, d = futures[fut], fut.result()
            stats[d.status] += 1
            if d.status == "error":
                continue                                    # no record: retried next run
            flag = combine_flag(row["sponsorship_flag"], sponsorship_from_text(d.text))
            pay = d.pay or find_pay(d.text)
            conn.execute(
                """UPDATE jobs SET jd_text = COALESCE(?, jd_text), posted_at = COALESCE(posted_at, ?),
                       pay_min = COALESCE(pay_min, ?), pay_max = COALESCE(pay_max, ?), pay_unit = COALESCE(pay_unit, ?),
                       sponsorship_flag = ?
                   WHERE id = ?""",
                (d.text or None, d.posted, pay and pay["min"], pay and pay["max"], pay and pay["unit"], flag, row["id"]),
            )
            if d.status == "closed":
                conn.execute("UPDATE jobs SET is_open = 0, closed_at = ? WHERE id = ?", (now_iso, row["id"]))
                closed_ids.append(row["id"])
            if pay:
                stats["with_pay"] += 1
            if flag != (row["sponsorship_flag"] or "none_stated"):
                stats[f"flag_{flag}"] += 1
            rec = {**asdict(d), "checked_at": now_iso, "text_len": len(d.text)}
            rec.pop("text")
            if GH_COMPANY_PAGE.search(row["url"]):
                rec["gh_tried"] = GH_TRY
            _record_path(cache_dir, row["id"]).write_text(json.dumps(rec))
            if n % 50 == 0:
                conn.commit()
            if progress:
                progress(n, len(todo), row["company"], d.status)
    conn.commit()
    return {"checked": len(todo), **dict(stats), "closed_ids": closed_ids}
