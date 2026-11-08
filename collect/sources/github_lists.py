"""Community GitHub job lists (SimplifyJobs, vanshb03): read `.github/scripts/listings.json`.

Plain HTTPS download (no git needed on Windows); all filters come from config; short links are
resolved to the real posting URL so the id matches other sources (D25).
"""
from __future__ import annotations

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from agent.config import AppConfig, GithubList
from collect.filters import TitleRules, is_us
from collect.models import Job
from collect.urls import board_key, normalize_url

RAW_URL = "https://raw.githubusercontent.com/{repo}/HEAD/.github/scripts/listings.json"
SHORTENERS = {"go.vansh.nyc", "bit.ly", "tinyurl.com"}
SPONSORSHIP = {
    "offers sponsorship": "offers",
    "does not offer sponsorship": "explicitly_no",
    "u.s. citizenship is required": "citizenship_required",
}
HARDWARE_CATEGORIES = {"hardware", "hardware engineering"}


def fetch_listings(client: httpx.Client, repo: str) -> list[dict]:
    r = client.get(RAW_URL.format(repo=repo), follow_redirects=True)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        raise ValueError(f"{repo}: listings.json is not a list")
    return data


def _term_ok(item: dict, terms: list[str]) -> bool:
    if item.get("terms"):
        return any(t in terms for t in item["terms"])
    if item.get("season"):                        # vanshb03: repo is already Summer 2027, field is just the season
        return item["season"] in {t.split()[0] for t in terms}
    return False


def parse_listings(items: list[dict], lst: GithubList, cfg: AppConfig, rules: TitleRules,
                   now: datetime) -> tuple[list[Job], Counter]:
    """Filter raw list items into Jobs. Returns (jobs, counts of why items were dropped)."""
    prefs = cfg.preferences
    stats: Counter = Counter(listed=len(items))
    out: dict[str, Job] = {}
    for x in items:
        if not x.get("active") or not x.get("is_visible", True):
            continue
        stats["active"] += 1
        if lst.job_type == "intern":
            if not prefs.job_types.intern.enabled or not _term_ok(x, prefs.job_types.intern.terms):
                stats["drop_term"] += 1
                continue
        else:
            age_days = (now.timestamp() - (x.get("date_posted") or 0)) / 86400
            if not prefs.job_types.new_grad.enabled or age_days > prefs.job_types.new_grad.max_posting_age_days:
                stats["drop_too_old"] += 1
                continue
        title, company = (x.get("title") or "").strip(), (x.get("company_name") or "").strip()
        if not title or not company or not x.get("url"):
            stats["drop_incomplete"] += 1
            continue
        if (x.get("category") or "").lower() in HARDWARE_CATEGORIES:
            stats["drop_other_field"] += 1
            continue
        reason = rules.exclusion(title, company)
        if not reason and x.get("degrees") == ["PhD"]:
            reason = "phd_only"
        if reason:
            stats[f"drop_{reason}"] += 1
            continue
        direction = rules.classify(title)
        if not direction:
            stats["drop_no_direction"] += 1
            continue
        locations = [loc for loc in (x.get("locations") or []) if loc]
        if prefs.location.country == "US" and not is_us(locations, title):
            stats["drop_non_us"] += 1
            continue
        flag = SPONSORSHIP.get((x.get("sponsorship") or "").strip().lower(), "none_stated")
        if flag == "explicitly_no" and lst.job_type == "new_grad" and prefs.work_authorization.skip_explicit_no_sponsorship:
            stats["drop_no_sponsorship"] += 1      # D8 applies to full-time only (D24)
            continue
        ts = x.get("date_posted")
        job = Job(
            source=lst.name, company=company, title=title, url=x["url"], job_type=lst.job_type,
            direction=direction, locations=locations, sponsorship_flag=flag,
            posted_at=datetime.fromtimestamp(ts, now.tzinfo).isoformat(timespec="seconds") if ts else None,
        )
        out.setdefault(job.id, job)
    stats["kept"] = len(out)
    return list(out.values()), stats


def _is_short(url: str) -> bool:
    return urlsplit(url).netloc.lower() in SHORTENERS


def _resolve_one(client: httpx.Client, url: str, max_hops: int = 5) -> str | None:
    cur = url
    for _ in range(max_hops):
        try:
            r = client.get(cur, follow_redirects=False)
        except httpx.HTTPError:
            return None
        loc = r.headers.get("location")
        if not (300 <= r.status_code < 400 and loc):
            return None if _is_short(cur) else cur
        cur = urljoin(cur, loc)
        if not _is_short(cur):
            return cur
    return None


def resolve_shortlinks(jobs: list[Job], client: httpx.Client, cache_path: Path,
                       workers: int = 8) -> tuple[list[Job], int]:
    """Replace short-link URLs with the real posting URL (cached). Jobs that cannot be resolved
    are left out this run (their id would change later otherwise) and counted."""
    cache: dict[str, str] = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    todo = sorted({j.url for j in jobs if _is_short(j.url) and j.url not in cache})
    if todo:
        with ThreadPoolExecutor(workers) as ex:
            for short, real in zip(todo, ex.map(lambda u: _resolve_one(client, u), todo)):
                if real:
                    cache[short] = normalize_url(real)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=0, sort_keys=True), encoding="utf-8")
    kept, unresolved = {}, 0
    for j in jobs:
        if _is_short(j.url):
            if j.url not in cache:
                unresolved += 1
                continue
            j.url = cache[j.url]
        kept.setdefault(j.id, j)
    return list(kept.values()), unresolved


def collect(cfg: AppConfig, client: httpx.Client, now: datetime, cache_dir: Path) -> tuple[list[Job], dict, dict]:
    """Fetch and filter every configured list. A failing list is reported, not fatal.

    Also returns what the lists reveal about other sources, from every active item (not only kept ones):
    {"names": {(ats, board): company}, "workday_sites": {(host, site)}}.
    """
    rules = TitleRules.from_config(cfg)
    jobs: list[Job] = []
    report: dict = {}
    names: dict[tuple[str, str], str] = {}
    for lst in cfg.sources.github_lists:
        try:
            items = fetch_listings(client, lst.repo)
        except (httpx.HTTPError, ValueError) as e:
            report[lst.name] = {"error": str(e)[:200]}
            continue
        for x in items:
            if x.get("active") and x.get("company_name") and (key := board_key(x.get("url", ""))):
                names.setdefault(key, x["company_name"].strip())
        found, stats = parse_listings(items, lst, cfg, rules, now)
        found, unresolved = resolve_shortlinks(found, client, cache_dir / "shortlinks.json")
        if unresolved:
            stats["drop_unresolved_shortlink"] = unresolved
        stats["kept"] = len(found)
        report[lst.name] = dict(stats)
        jobs.extend(found)
    sites = {tuple(b.split("/", 1)) for a, b in names if a == "workday"}
    return jobs, report, {"names": names, "workday_sites": sites}
