"""Collection pipeline (DESIGN 7.1).

Phase 1 so far: GitHub lists -> company boards (Greenhouse / Lever / Ashby) -> Workday -> jobs table,
with cross-source merging, closing of vanished postings and the first-run baseline, then enrich
(open check, JD, pay, sponsorship wording) and the H-1B lookup. Scoring comes next.
"""
from __future__ import annotations

import json
import sqlite3
import traceback
from collections import Counter
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import httpx

from agent.config import AppConfig
from agent.paths import DATA_DIR
from agent.runs import finish_run, start_run
from collect import live
from collect.models import Job
from collect.enrich import enrich_jobs
from collect.h1b import update_h1b
from collect.score import score_jobs
from collect.sources import boards, github_lists, workday
from collect.store import close_missing, get_baseline, keep_blocked_sites, set_baseline, upsert_jobs
from collect.urls import board_key

ALL_SOURCES = ("lists", "boards", "workday")
UNRESOLVED_KEY = "boards_unresolved_checked_at"
UNRESOLVED_EVERY = timedelta(days=7)


def _known_from_db(conn: sqlite3.Connection) -> tuple[dict[tuple[str, str], str], set[tuple[str, str]]]:
    names: dict[tuple[str, str], str] = {}
    for row in conn.execute("SELECT url, company FROM jobs ORDER BY first_seen"):
        if key := board_key(row["url"]):
            names.setdefault(key, row["company"])
    sites = {tuple(b.split("/", 1)) for a, b in names if a == "workday"}
    return names, sites


def _unresolved_due(conn: sqlite3.Connection, now: datetime) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (UNRESOLVED_KEY,)).fetchone()
    return row is None or now - datetime.fromisoformat(row["value"]) >= UNRESOLVED_EVERY


def _previous_full_runs(conn: sqlite3.Connection, limit: int) -> list[datetime]:
    out = []
    for row in conn.execute("SELECT started_at, summary FROM runs WHERE task = 'collect' AND ok = 1 ORDER BY id DESC"):
        if json.loads(row["summary"] or "{}").get("full"):
            out.append(datetime.fromisoformat(row["started_at"]))
            if len(out) >= limit:
                break
    return out


def enrich_and_h1b(conn: sqlite3.Connection, cfg: AppConfig, client: httpx.Client, now: datetime,
                   say: Callable[[str], None]) -> dict:
    """Steps 5-6 for every open job not checked yet (see collect/enrich.py, collect/h1b.py)."""
    say("Enrich: open check, JD, pay ...")
    live.step("enrich")

    def tick(done, total, company=None, status=None):
        live.done(done, total, note={"name": company, "status": status} if company else None)
        if done % 200 == 0 or done == total:
            say(f"  enrich {done}/{total}")
    er = enrich_jobs(conn, client, now, DATA_DIR / "cache" / "jd",
                     workday_interval=60 / cfg.sources.workday.max_requests_per_minute_per_server, progress=tick)
    say("H-1B lookup ...")
    live.step("h1b")

    def tick(done, total):  # noqa: F811
        live.done(done, total)
        say(f"  H-1B {done}/{total} employers")
    hr = update_h1b(conn, client, now, DATA_DIR / "cache" / "h1b_employers.json", progress=tick)
    return {"enrich": er, "h1b": hr}


def run_collect(conn: sqlite3.Connection, cfg: AppConfig, client: httpx.Client, now: datetime | None = None,
                sources: tuple[str, ...] = ALL_SOURCES, progress: Callable[[str], None] | None = None,
                enrich: bool = True) -> dict:
    now = now or datetime.now(ZoneInfo(cfg.schedule.timezone))
    say = progress or (lambda msg: None)
    run_id = start_run(conn, "collect", now)
    live.begin(now.tzinfo)
    try:
        report: dict = {}
        jobs: list[Job] = []
        names, sites = _known_from_db(conn)

        if "lists" in sources:
            say("GitHub lists ...")
            live.step("lists")
            found, rep, disc = github_lists.collect(cfg, client, now, DATA_DIR / "cache")
            jobs += found
            report.update(rep)
            names = {**disc["names"], **names}           # earlier names win: keeps company names stable
            sites |= disc["workday_sites"]

        if "boards" in sources:
            due = _unresolved_due(conn, now)
            say(f"Company boards (Greenhouse / Lever / Ashby){' + weekly retry of unresolved slugs' if due else ''} ...")
            live.step("boards")
            found, report["boards"] = boards.collect(cfg, client, now, names, include_unresolved=due)
            jobs += found
            if due:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                             (UNRESOLVED_KEY, now.isoformat(timespec="seconds")))
                conn.commit()

        if "workday" in sources:
            say(f"Workday: {len(sites)} career sites ...")
            live.step("workday", total=len(sites))
            tick = lambda done, total: say(f"  Workday {done}/{total} sites") if done % 50 == 0 or done == total else None  # noqa: E731
            found, report["workday"] = workday.collect(cfg, client, now, sites, names, progress=tick, watch=_watch_workday)
            jobs += found

        # the same posting can come from several sources: keep the first one seen (lists > boards > workday)
        unique = list({j.id: j for j in reversed(jobs)}.values())[::-1]
        res = upsert_jobs(conn, unique, now.isoformat(timespec="seconds"))
        if isinstance(report.get("workday"), dict):          # blocked sites keep their jobs open today (D88)
            blocked = report["workday"].pop("sites_blocked", [])
            report["workday"]["sites_blocked"] = len(blocked)
            report["workday"]["kept_on_blocked_sites"] = keep_blocked_sites(conn, blocked, now.isoformat(timespec="seconds"))

        # Full = every source ran and every GitHub list downloaded. Only full runs set the baseline
        # and count toward closing (D26, D31): a partial run must not make other sources' jobs look gone.
        full = set(sources) == set(ALL_SOURCES) and not any(
            isinstance(v, dict) and "error" in v for k, v in report.items() if k not in ("boards", "workday"))
        baseline = get_baseline(conn)
        is_baseline = full and baseline is None
        if is_baseline:
            set_baseline(conn, now)
        new_ids = [] if (is_baseline or (baseline is None)) else res.inserted
        closed = 0
        if full:
            starts = [now] + _previous_full_runs(conn, cfg.sources.close_after_missed_runs - 1)
            closed = close_missing(conn, starts, cfg.sources.close_after_missed_runs, now)

        extra: dict = {}
        if enrich:
            extra = enrich_and_h1b(conn, cfg, client, now, say)
            gone = set(extra["enrich"].pop("closed_ids"))
            extra["enrich"]["closed"] = len(gone)
            new_ids = [i for i in new_ids if i not in gone]        # verified closed: nothing to prepare
        say("Scoring ...")
        live.step("score")
        extra["score"] = score_jobs(conn, cfg, now)

        summary = {
            "sources": report,
            "full": full,
            "baseline": is_baseline,
            "total_unique": len(unique),
            "by_source": dict(Counter(j.source for j in unique).most_common()),
            "by_direction": dict(Counter(j.direction for j in unique).most_common()),
            "by_job_type": dict(Counter(j.job_type for j in unique)),
            **res.counts(),
            "new": len(new_ids),            # handed to auto-prepare from phase 4 on
            "new_ids": new_ids,
            "closed": closed,
            **extra,
        }
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=True, summary=summary)
        return summary
    except Exception:
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=False, error=traceback.format_exc()[-2000:])
        raise
    finally:
        live.end()


def _watch_workday(event: str, server: str, name: str, done: int = 0, total: int = 0, rows: int = 0,
                   blocked: bool = False) -> None:
    """Each Workday site as it is searched, for the Today page (D92)."""
    if event == "start":
        live.working(server, name)
    else:
        live.done(done, total, slot=server, note={"name": name, "server": server, "rows": rows, "blocked": blocked})
