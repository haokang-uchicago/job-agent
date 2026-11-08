"""Greenhouse / Lever / Ashby official public job-board APIs, queried by company slug (sources.yaml).

Slugs under `unresolved` are tried on all three systems, at most once a week (the caller decides).
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime

import httpx

from agent.config import AppConfig
from collect.filters import JobTypeRules, TitleRules, is_us
from collect.models import Job

API = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}",
}


@dataclass
class Posting:
    """One raw posting from a board, before filtering."""
    ats: str
    slug: str
    company: str | None
    title: str
    url: str
    locations: list[str]
    posted: str | int | float | None


def _parse(ats: str, slug: str, data) -> list[Posting]:
    out = []
    if ats == "greenhouse":
        for x in data.get("jobs", []):
            out.append(Posting(ats, slug, x.get("company_name"), x.get("title", ""), x.get("absolute_url", ""),
                               [(x.get("location") or {}).get("name", "")], x.get("first_published") or x.get("updated_at")))
    elif ats == "lever":
        for x in data:
            c = x.get("categories") or {}
            locs = c.get("allLocations") or [c.get("location", "")]
            out.append(Posting(ats, slug, None, x.get("text", ""), x.get("hostedUrl", ""), locs, x.get("createdAt")))
    elif ats == "ashby":
        for x in data.get("jobs", []):
            if x.get("isListed") is False:
                continue
            locs = [x.get("location", "")] + [s.get("location", "") for s in x.get("secondaryLocations") or []]
            out.append(Posting(ats, slug, None, x.get("title", ""), x.get("jobUrl", ""), locs, x.get("publishedAt")))
    for p in out:
        p.locations = [loc for loc in p.locations if loc]
    return out


def fetch_board(client: httpx.Client, ats: str, slug: str) -> list[Posting] | None:
    """Postings on one board, or None if the board does not exist / did not answer."""
    try:
        r = client.get(API[ats].format(slug=slug))
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    try:
        data = r.json()
    except ValueError:
        return None
    if ats == "lever" and not isinstance(data, list):
        return None
    return _parse(ats, slug, data)


def to_datetime(v, tz) -> datetime | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, tz)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).astimezone(tz)
    except ValueError:
        return None


def screen(postings: list[Posting], cfg: AppConfig, rules: TitleRules, types: JobTypeRules,
           names: dict[tuple[str, str], str], now: datetime, source: str | None = None) -> tuple[list[Job], Counter]:
    """Apply the same filters as the GitHub lists to title-only postings."""
    stats: Counter = Counter(listed=len(postings))
    out: dict[str, Job] = {}
    for p in postings:
        title = " ".join(p.title.split())
        company = names.get((p.ats, p.slug)) or p.company or p.slug.replace("-", " ").title()
        if not title or not p.url:
            stats["drop_incomplete"] += 1
            continue
        job_type, reason = types.job_type(title)
        if not job_type:
            stats[reason] += 1
            continue
        posted = to_datetime(p.posted, now.tzinfo)
        if job_type == "new_grad" and posted and (now - posted).days > types.max_age_days:
            stats["drop_too_old"] += 1
            continue
        reason = rules.exclusion(title, company)
        if reason:
            stats[f"drop_{reason}"] += 1
            continue
        direction = rules.classify(title)
        if not direction:
            stats["drop_no_direction"] += 1
            continue
        if cfg.preferences.location.country == "US" and not is_us(p.locations, title):
            stats["drop_non_us"] += 1
            continue
        job = Job(source=source or p.ats, company=company, title=title, url=p.url, job_type=job_type,
                  direction=direction, locations=p.locations,
                  posted_at=posted.isoformat(timespec="seconds") if posted else None)
        out.setdefault(job.id, job)
    stats["kept"] = len(out)
    return list(out.values()), stats


def collect(cfg: AppConfig, client: httpx.Client, now: datetime, names: dict[tuple[str, str], str],
            include_unresolved: bool, workers: int = 8) -> tuple[list[Job], dict]:
    boards = cfg.sources.company_boards
    tasks = [(ats, s) for ats in ("greenhouse", "lever", "ashby") for s in getattr(boards, ats)]
    if include_unresolved:
        tasks += [(ats, s) for s in boards.unresolved for ats in ("greenhouse", "lever", "ashby")]
    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(lambda t: (t, fetch_board(client, *t)), tasks))

    configured = {(ats, s) for ats in ("greenhouse", "lever", "ashby") for s in getattr(boards, ats)}
    postings: list[Posting] = []
    no_answer, found_unresolved = [], []
    for (ats, slug), res in results:
        if res is None:
            if (ats, slug) in configured:
                no_answer.append(f"{ats}:{slug}")
            continue
        if (ats, slug) not in configured:
            found_unresolved.append(f"{ats}:{slug}")
        postings.extend(res)

    rules, types = TitleRules.from_config(cfg), JobTypeRules.from_config(cfg)
    jobs, stats = screen(postings, cfg, rules, types, names, now)
    report = {
        **dict(stats),
        "boards_answered": sum(1 for _, r in results if r is not None),
        "boards_no_answer": no_answer,                   # configured boards that failed today
        "unresolved_checked": include_unresolved,
        "unresolved_found": found_unresolved,            # move these into the right list in sources.yaml
    }
    return jobs, report
