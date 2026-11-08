"""H-1B lookup (DESIGN 7.1 step 6): has this employer filed H-1B LCAs, and for roles like ours?

Source: h1bdata.info, a public mirror of the US Dept. of Labor LCA disclosure data.
One request per employer per year, without a job-title filter (the site's title filter drops
most rows), then titles are grouped into families here. Records are cached in
data/cache/h1b_employers.json; only employers missing from the cache are looked up.

total    = all LCAs the employer filed in the last two years (does it sponsor at all?)
filings  = LCAs for titles in our families (data / ML / analytics / product / software)
LCA salaries are full-time base pay, a useful benchmark.
"""
from __future__ import annotations

import html
import json
import re
import sqlite3
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable

import httpx

URL = "https://h1bdata.info/index.php"
METHOD = "employer-v2"          # records made another way are looked up again
FAMILIES = {"Data Scientist": "data scien", "Data Engineer": "data engineer", "ML Engineer": "machine learning",
            "Data / BI Analyst": "data analyst", "Product Manager": "product manager", "Software (data/AI)": "software engineer"}
ROW = re.compile(r"<tr><td><a[^>]*>([^<]+)</a></td><td><a[^>]*>([^<]+)</a></td><td><a[^>]*>([\d,]+)</a></td><td><a[^>]*>([^<]+)</a></td>", re.I)
STOP = re.compile(r"\b(the|inc|inc\.|llc|l\.l\.c\.|corp|corporation|co|company|ltd|group|holdings|technologies|technology|"
                  r"usa|us|america|north america|lp|l\.p\.)\b\.?", re.I)


def query_names(company: str) -> list[str]:
    """Employer-name prefixes to try: 'Capital One Financial Corp.' -> ['Capital One', 'CapitalOne'].

    Up to two meaningful words, stopping at '&' ('Procter & Gamble' -> 'Procter'); the joined
    form catches filings like 'JPMORGAN CHASE' for 'JP Morgan Chase', the hyphenated one 'T-MOBILE'.
    """
    c = re.sub(r"\(.*?\)", " ", company)
    c = STOP.sub(" ", c)
    words = re.sub(r"[^A-Za-z0-9& ]+", " ", c).split()
    if "&" in words:
        words = words[: max(1, words.index("&"))]
    words = [w for w in words if w != "&"][:2] or [company]
    names = [" ".join(words)]
    if len(words) == 2:
        names.append("".join(words))
    if "-" in c:                                      # 'T-Mobile' only matches with the hyphen
        hy = re.sub(r"[^A-Za-z0-9&\- ]+", " ", c).split()
        if "&" in hy:
            hy = hy[: max(1, hy.index("&"))]
        names.append(" ".join(hy[:2]))
    return list(dict.fromkeys(names))


def parse_rows(page: str) -> list[tuple[str, str, int, str]]:
    return [(html.unescape(e).strip(), html.unescape(t).strip(), int(s.replace(",", "")), loc.strip())
            for e, t, s, loc in ROW.findall(page)]


def family(title: str) -> str | None:
    t = title.lower()
    return next((f for f, frag in FAMILIES.items() if frag in t), None)


def _fetch(client: httpx.Client, em: str, year: int, sleep: Callable[[float], None]) -> list | None:
    for attempt in range(3):
        try:
            r = client.get(URL, params={"em": em, "job": "", "city": "", "year": year}, follow_redirects=True)
            if r.status_code == 200:
                return parse_rows(r.text)
        except httpx.HTTPError:
            pass
        sleep(2 + attempt * 3)
    return None


def lookup(client: httpx.Client, company: str, years: list[int], now: datetime,
           sleep: Callable[[float], None] | None = None) -> dict:
    sleep = sleep or time.sleep
    rec = {"query_name": None, "total": 0, "filings": 0, "by_family": {}, "titles": [], "employers_matched": [],
           "checked_at": now.date().isoformat(), "ok": True, "method": METHOD}
    rows: list = []
    for em in query_names(company):
        rows, failed = [], False
        for y in years:
            got = _fetch(client, em, y, sleep)
            if got is None:
                failed = True
                continue
            rows += got
            sleep(0.5)
        first = em.upper().split()[0]
        rows = [x for x in rows if x[0].upper().startswith(first)]   # the site matches loosely; keep this employer only
        rec["query_name"], rec["ok"] = em, not failed
        if rows or failed:
            break
    fams: dict[str, list[int]] = {}
    for _, title, salary, _ in rows:
        if (f := family(title)) and 30_000 < salary < 600_000:
            fams.setdefault(f, []).append(salary)
    for f, sal in fams.items():
        sal.sort()
        rec["by_family"][f] = {"n": len(sal), "median": int(statistics.median(sal)),
                               "p25": sal[len(sal) // 4], "p75": sal[(3 * len(sal)) // 4]}
    rec["total"] = len(rows)
    rec["filings"] = sum(len(s) for s in fams.values())
    rec["employers_matched"] = sorted({x[0] for x in rows})[:5]
    rec["titles"] = [t for t, _ in Counter(x[1] for x in rows if family(x[1])).most_common(6)]
    return rec


def load_cache(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_cache(path: Path, db: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(db, indent=1, sort_keys=True))
    tmp.replace(path)


def _usable(rec: dict | None) -> bool:
    return bool(rec and rec.get("ok") and rec.get("method") == METHOD)


def summary(rec: dict) -> dict:
    """What goes into jobs.h1b_summary."""
    return {"total": rec["total"], "filings": rec["filings"], "by_family": rec["by_family"], "checked_at": rec["checked_at"]}


def update_h1b(conn: sqlite3.Connection, client: httpx.Client, now: datetime, cache_path: Path, workers: int = 4,
               sleep: Callable[[float], None] | None = None, progress: Callable[[int, int], None] | None = None) -> dict:
    db = load_cache(cache_path)
    by_lower = {k.lower(): k for k in db}
    companies = sorted({r["company"] for r in conn.execute("SELECT DISTINCT company FROM jobs WHERE is_open = 1")})
    todo = [c for c in companies if not _usable(db.get(by_lower.get(c.lower(), "")))]
    years = [now.year - 1, now.year - 2]
    done, stopped = 0, False
    chunk = workers * 5
    with ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(todo), chunk):
            part = todo[start:start + chunk]
            recs = list(pool.map(lambda c: lookup(client, c, years, now, sleep), part))
            for company, rec in zip(part, recs):
                db[by_lower.get(company.lower(), company)] = rec
            done += len(part)
            save_cache(cache_path, db)
            if progress:
                progress(done, len(todo))
            if all(not r["ok"] for r in recs):
                stopped = True                  # site down or blocking us: try the rest next run
                break

    by_lower = {k.lower(): v for k, v in db.items()}
    # a failed lookup is "unknown", not "no filings": leave h1b_summary empty until it succeeds
    rows = [(json.dumps(summary(by_lower[c.lower()])), c) for c in companies if _usable(by_lower.get(c.lower()))]
    conn.executemany("UPDATE jobs SET h1b_summary = ? WHERE company = ?", rows)
    conn.commit()
    return {"companies": len(companies), "looked_up": done, "stopped_early": stopped,
            "failed": sum(1 for c in todo[:done] if not by_lower[c.lower()].get("ok")),
            "sponsors": sum(1 for c in companies if _usable(by_lower.get(c.lower())) and by_lower[c.lower()]["total"]),
            "with_filings": sum(1 for c in companies if _usable(by_lower.get(c.lower())) and by_lower[c.lower()]["filings"])}
