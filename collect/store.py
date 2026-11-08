"""Write collected jobs into the jobs table.

New id  -> insert with first_seen = last_seen = now.
Seen id -> refresh last_seen and reopen it; fill fields that were empty, never overwrite
           first_seen or the original source.
Cross-source merging, closing and the first-run baseline come in phase 1 step 4.
"""
from __future__ import annotations

import sqlite3

from collect.models import Job


def upsert_jobs(conn: sqlite3.Connection, jobs: list[Job], now_iso: str) -> dict[str, int]:
    inserted = updated = 0
    for j in jobs:
        cur = conn.execute(
            """UPDATE jobs SET last_seen = ?, is_open = 1, closed_at = NULL,
                   location = COALESCE(location, ?), posted_at = COALESCE(posted_at, ?),
                   sponsorship_flag = CASE WHEN sponsorship_flag IS NULL OR sponsorship_flag = 'none_stated'
                                           THEN ? ELSE sponsorship_flag END
               WHERE id = ?""",
            (now_iso, j.location or None, j.posted_at, j.sponsorship_flag, j.id),
        )
        if cur.rowcount:
            updated += 1
            continue
        conn.execute(
            """INSERT INTO jobs (id, source, ats, company, title, url, location, direction, job_type,
                                 posted_at, first_seen, last_seen, sponsorship_flag)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (j.id, j.source, j.ats, j.company, j.title, j.url, j.location or None, j.direction, j.job_type,
             j.posted_at, now_iso, now_iso, j.sponsorship_flag),
        )
        inserted += 1
    conn.commit()
    return {"inserted": inserted, "updated": updated}
