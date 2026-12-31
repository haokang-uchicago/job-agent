"""Keep the jobs table in step with each collection (DESIGN 7.1 step 4).

- Same id                        -> same posting: refresh last_seen, reopen if it was closed.
- Same company + title + type    -> same posting under another URL (D25): merged into the
                                    existing row (locations combined), no new row.
- Same address but for letter case (Workday: ".../Search/job/..." and ".../search/job/...", listed by
  two company names) -> the same posting, merged the same way.
- Otherwise                      -> new row, first_seen = last_seen = this run.
- Not seen in N consecutive full collections -> closed (D31). Seen again -> reopened.
- The first full collection is the baseline (D26): its jobs are never "new".
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime

from collect.models import Job

BASELINE_KEY = "baseline_at"


def job_key(company: str, title: str, job_type: str) -> tuple[str, str, str]:
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()  # noqa: E731
    return norm(company), norm(title), job_type or ""


def url_key(url: str | None) -> str:
    """The address with letter case ignored: Workday serves the same posting under /Search/ and /search/."""
    from collect.urls import normalize_url
    return normalize_url(url or "").lower()


def _merge_locations(old: str | None, new: str) -> str | None:
    parts = [p for p in (old or "").split("; ") if p]
    parts += [p for p in new.split("; ") if p and p not in parts]
    return "; ".join(parts) or None


@dataclass
class UpsertResult:
    inserted: list[str] = field(default_factory=list)   # ids of rows created in this run
    updated: int = 0                                     # seen again under the same id
    merged: int = 0                                      # seen under another URL, merged into an existing row

    def counts(self) -> dict[str, int]:
        return {"inserted": len(self.inserted), "updated": self.updated, "merged": self.merged}


def upsert_jobs(conn: sqlite3.Connection, jobs: list[Job], now_iso: str) -> UpsertResult:
    res = UpsertResult()
    by_id: dict[str, sqlite3.Row] = {}
    by_key: dict[tuple, str] = {}
    by_url: dict[str, str] = {}
    for row in conn.execute("SELECT id, company, title, job_type, location, url FROM jobs ORDER BY first_seen, id"):
        by_id[row["id"]] = row
        by_key.setdefault(job_key(row["company"], row["title"], row["job_type"]), row["id"])
        by_url.setdefault(url_key(row["url"]), row["id"])

    for j in jobs:
        target = (j.id if j.id in by_id else by_key.get(job_key(j.company, j.title, j.job_type))
                  or by_url.get(url_key(j.url)))
        if target:
            loc = _merge_locations(by_id[target]["location"], j.location)
            conn.execute(
                """UPDATE jobs SET last_seen = ?, is_open = 1, closed_at = NULL, location = ?,
                       direction = ?, job_type = ?,            -- derived from config: follow config changes
                       posted_at = COALESCE(posted_at, ?),
                       sponsorship_flag = CASE WHEN sponsorship_flag IS NULL OR sponsorship_flag = 'none_stated'
                                               THEN ? ELSE sponsorship_flag END
                   WHERE id = ?""",
                (now_iso, loc, j.direction, j.job_type, j.posted_at, j.sponsorship_flag, target),
            )
            by_id[target] = {**dict(by_id[target]), "location": loc}
            if target == j.id:
                res.updated += 1
            else:
                res.merged += 1
            continue
        conn.execute(
            """INSERT INTO jobs (id, source, ats, company, title, url, location, direction, job_type,
                                 posted_at, first_seen, last_seen, sponsorship_flag)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (j.id, j.source, j.ats, j.company, j.title, j.url, j.location or None, j.direction, j.job_type,
             j.posted_at, now_iso, now_iso, j.sponsorship_flag),
        )
        by_id[j.id] = {"id": j.id, "company": j.company, "title": j.title, "job_type": j.job_type, "location": j.location or None}
        by_key[job_key(j.company, j.title, j.job_type)] = j.id
        by_url.setdefault(url_key(j.url), j.id)
        res.inserted.append(j.id)
    conn.commit()
    return res


def keep_blocked_sites(conn: sqlite3.Connection, site_keys: list[str], now_iso: str) -> int:
    """Workday sites that blocked today's search (rate limit, human check, server error): their open jobs
    count as seen, so a blocked day neither skips them nor moves them toward closing (D88).
    `site_keys` are "host/site", the start of each job's address."""
    n = 0
    for key in site_keys:
        cur = conn.execute("UPDATE jobs SET last_seen = ? WHERE is_open = 1 AND source = 'workday' AND last_seen < ? "
                           "AND url LIKE ?", (now_iso, now_iso, f"https://{key}/%"))
        n += cur.rowcount
    conn.commit()
    return n


def close_missing(conn: sqlite3.Connection, full_run_starts: list[datetime], missed_runs: int, now: datetime) -> int:
    """Close open jobs not seen in the last `missed_runs` full collections.

    `full_run_starts` are the start times of successful full collections, newest first, including
    the current one. Nothing is closed until there have been that many full collections.
    """
    if len(full_run_starts) < missed_runs:
        return 0
    cutoff = sorted(full_run_starts, reverse=True)[missed_runs - 1]
    stale = [r["id"] for r in conn.execute("SELECT id, last_seen FROM jobs WHERE is_open = 1 AND source != 'manual'")
             if datetime.fromisoformat(r["last_seen"]) < cutoff]
    conn.executemany("UPDATE jobs SET is_open = 0, closed_at = ? WHERE id = ?",
                     [(now.isoformat(timespec="seconds"), i) for i in stale])
    conn.commit()
    return len(stale)


def latest_full_run(conn: sqlite3.Connection) -> datetime | None:
    """Start of the newest successful full collection (every source ran), or None."""
    for row in conn.execute("SELECT started_at, summary FROM runs WHERE task = 'collect' AND ok = 1 ORDER BY id DESC"):
        if json.loads(row["summary"] or "{}").get("full"):
            return datetime.fromisoformat(row["started_at"])
    return None


def missed_latest_full_run(job, latest: datetime | None) -> bool:
    """True when the newest full collection did not see this job: it has most likely closed, even though
    it only counts as closed after `close_after_missed_runs` such runs. Manual jobs are never collected."""
    return (latest is not None and job["source"] != "manual" and bool(job["last_seen"])
            and datetime.fromisoformat(job["last_seen"]) < latest)


def get_baseline(conn: sqlite3.Connection) -> datetime | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (BASELINE_KEY,)).fetchone()
    return datetime.fromisoformat(row["value"]) if row else None


def set_baseline(conn: sqlite3.Connection, at: datetime) -> None:
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (BASELINE_KEY, at.isoformat(timespec="seconds")))
    conn.commit()


def new_jobs_on(conn: sqlite3.Connection, day: date) -> list[sqlite3.Row]:
    """Jobs that first appeared on `day` (schedule timezone, D26), excluding the baseline. Open ones only."""
    base = get_baseline(conn)
    if base is None:
        return []
    rows = conn.execute("SELECT * FROM jobs WHERE is_open = 1 AND dismissed = 0 AND substr(first_seen, 1, 10) = ?",
                        (day.isoformat(),)).fetchall()
    return [r for r in rows if datetime.fromisoformat(r["first_seen"]) > base]
