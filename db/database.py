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


def init_db(path: Path = DB_PATH, schema_path: Path = SCHEMA_PATH) -> list[str]:
    """Create all tables (idempotent: safe to run on an existing database). Returns table names."""
    conn = connect(path)
    try:
        conn.executescript(schema_path.read_text(encoding="utf-8"))
        return table_names(conn)
    finally:
        conn.close()


def table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]
