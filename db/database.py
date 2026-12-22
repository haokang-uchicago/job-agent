"""SQLite access. data/agent.db is the single source of truth (D13)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from agent.paths import DB_PATH, SCHEMA_PATH


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database with the settings every caller needs.

    WAL mode lets the web server read while a scheduled job writes.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


# Columns added after a table first shipped. CREATE TABLE IF NOT EXISTS does not add them to an
# existing database, so init_db adds any that are missing. Only ever append here.
ADDED_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "emails": [("summary", "TEXT"), ("deadline", "TEXT"), ("classified_by", "TEXT")],   # 2026-11-09, phase 2 step 4
    "kb_entries": [("description", "TEXT")],                                           # 2026-11-10, phase 4 step 8
    "kb_pending": [("description", "TEXT"), ("section", "TEXT"),
                   ("suggestion", "TEXT")],                                         # 2026-12-20, D65
}


def init_db(path: Path = DB_PATH, schema_path: Path = SCHEMA_PATH) -> list[str]:
    """Create all tables (idempotent: safe to run on an existing database). Returns table names."""
    conn = connect(path)
    try:
        conn.executescript(schema_path.read_text(encoding="utf-8"))
        for table, cols in ADDED_COLUMNS.items():
            have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, kind in cols:
                if name not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        conn.commit()
        return table_names(conn)
    finally:
        conn.close()


def table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]
