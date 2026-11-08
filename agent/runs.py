"""Record every scheduled / manual task in the runs table."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime


def start_run(conn: sqlite3.Connection, task: str, now: datetime) -> int:
    cur = conn.execute("INSERT INTO runs (task, started_at) VALUES (?, ?)", (task, now.isoformat(timespec="seconds")))
    conn.commit()
    return cur.lastrowid


def finish_run(conn: sqlite3.Connection, run_id: int, now: datetime, ok: bool,
               summary: dict | None = None, error: str | None = None) -> None:
    conn.execute(
        "UPDATE runs SET finished_at = ?, ok = ?, summary = ?, error = ? WHERE id = ?",
        (now.isoformat(timespec="seconds"), int(ok), json.dumps(summary or {}, ensure_ascii=False), error, run_id),
    )
    conn.commit()
