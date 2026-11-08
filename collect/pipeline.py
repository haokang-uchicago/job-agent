"""Collection pipeline (DESIGN 7.1). Step 2 of phase 1: GitHub lists -> jobs table.

Later steps add company boards, Workday, incremental closing, enrich, H-1B and scoring here.
"""
from __future__ import annotations

import sqlite3
import traceback
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from agent.config import AppConfig
from agent.paths import DATA_DIR
from agent.runs import finish_run, start_run
from collect.sources import github_lists
from collect.store import upsert_jobs


def run_collect(conn: sqlite3.Connection, cfg: AppConfig, client: httpx.Client,
                now: datetime | None = None) -> dict:
    now = now or datetime.now(ZoneInfo(cfg.schedule.timezone))
    run_id = start_run(conn, "collect", now)
    try:
        jobs, report = github_lists.collect(cfg, client, now, DATA_DIR / "cache")
        # the same posting can sit in more than one list: keep the first
        unique = list({j.id: j for j in reversed(jobs)}.values())[::-1]
        counts = upsert_jobs(conn, unique, now.isoformat(timespec="seconds"))
        summary = {
            "sources": report,
            "total_unique": len(unique),
            "by_direction": dict(Counter(j.direction for j in unique).most_common()),
            "by_job_type": dict(Counter(j.job_type for j in unique)),
            **counts,
        }
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=True, summary=summary)
        return summary
    except Exception as e:
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=False, error=traceback.format_exc()[-2000:])
        raise e
