"""Notice changed resumes (D49, D62).

Every few minutes (and at start) each file in profile/resumes/ gets a content fingerprint (SHA-256)
compared with the one saved in settings.resume_hashes. The first run only saves them.

Since D61 / D62 the experience on each resume is used as it is (there is no fact sheet to keep in
step), so a changed resume is only noted in the log for now. Checking the basics on a resume (degree,
school, dates) against the knowledge base is the next step; reviews saved in settings
(`resume_review:<file>`) are kept for that and shown by the dashboard.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from agent.paths import PROFILE_DIR

RESUME_DIR = PROFILE_DIR / "resumes"
HASHES = "resume_hashes"
REVIEW = "resume_review:"


def fingerprints(folder: Path = RESUME_DIR) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob("*.pdf"))}


def _get(conn, key: str):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def _set(conn, key: str, value) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, json.dumps(value, ensure_ascii=False)))


def check_resumes(conn: sqlite3.Connection, now: datetime, folder: Path = RESUME_DIR) -> list[str]:
    """Save the current fingerprints. Returns the files that are new or changed since the last check
    (none on the very first run)."""
    saved = _get(conn, HASHES)
    current = fingerprints(folder)
    changed = [] if saved is None else [n for n, h in current.items() if saved.get(n) != h]
    _set(conn, HASHES, current)
    conn.commit()
    return changed


def reviews(conn: sqlite3.Connection) -> list[dict]:
    """Open reviews, newest first."""
    out = [json.loads(r["value"]) for r in conn.execute("SELECT value FROM settings WHERE key LIKE ?", (REVIEW + "%",))]
    return sorted(out, key=lambda r: r["found_at"], reverse=True)


def save_review(conn: sqlite3.Connection, review: dict) -> None:
    if all(i["status"] != "open" for i in review["items"]):
        conn.execute("DELETE FROM settings WHERE key = ?", (REVIEW + review["file"],))
    else:
        _set(conn, REVIEW + review["file"], review)
    conn.commit()
