"""Collection pipeline (DESIGN 7.1).

Phase 1 so far: GitHub lists -> company boards (Greenhouse / Lever / Ashby) -> Workday -> jobs table.
Later steps add incremental closing, enrich, H-1B and scoring here.
"""
from __future__ import annotations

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
from collect.models import Job
from collect.sources import boards, github_lists, workday
from collect.store import upsert_jobs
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


def run_collect(conn: sqlite3.Connection, cfg: AppConfig, client: httpx.Client, now: datetime | None = None,
                sources: tuple[str, ...] = ALL_SOURCES, progress: Callable[[str], None] | None = None) -> dict:
    now = now or datetime.now(ZoneInfo(cfg.schedule.timezone))
    say = progress or (lambda msg: None)
    run_id = start_run(conn, "collect", now)
    try:
        report: dict = {}
        jobs: list[Job] = []
        names, sites = _known_from_db(conn)

        if "lists" in sources:
            say("GitHub lists ...")
            found, rep, disc = github_lists.collect(cfg, client, now, DATA_DIR / "cache")
            jobs += found
            report.update(rep)
            names = {**disc["names"], **names}           # earlier names win: keeps company names stable
            sites |= disc["workday_sites"]

        if "boards" in sources:
            due = _unresolved_due(conn, now)
            say(f"Company boards (Greenhouse / Lever / Ashby){' + weekly retry of unresolved slugs' if due else ''} ...")
            found, report["boards"] = boards.collect(cfg, client, now, names, include_unresolved=due)
            jobs += found
            if due:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                             (UNRESOLVED_KEY, now.isoformat(timespec="seconds")))
                conn.commit()

        if "workday" in sources:
            say(f"Workday: {len(sites)} career sites ...")
            tick = lambda done, total: say(f"  Workday {done}/{total} sites") if done % 50 == 0 or done == total else None  # noqa: E731
            found, report["workday"] = workday.collect(cfg, client, now, sites, names, progress=tick)
            jobs += found

        # the same posting can come from several sources: keep the first one seen (lists > boards > workday)
        unique = list({j.id: j for j in reversed(jobs)}.values())[::-1]
        counts = upsert_jobs(conn, unique, now.isoformat(timespec="seconds"))
        summary = {
            "sources": report,
            "total_unique": len(unique),
            "by_source": dict(Counter(j.source for j in unique).most_common()),
            "by_direction": dict(Counter(j.direction for j in unique).most_common()),
            "by_job_type": dict(Counter(j.job_type for j in unique)),
            **counts,
        }
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=True, summary=summary)
        return summary
    except Exception:
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=False, error=traceback.format_exc()[-2000:])
        raise
