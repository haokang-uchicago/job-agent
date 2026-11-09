import sqlite3

import pytest

from db.database import connect, init_db

EXPECTED_TABLES = {
    "jobs", "applications", "form_answers", "approvals", "kb_entries", "kb_pending", "documents", "emails",
    "contacts", "outreach", "accounts", "action_log", "runs", "llm_usage", "settings",
}


def test_init_creates_all_tables(tmp_path):
    tables = init_db(tmp_path / "agent.db")
    assert EXPECTED_TABLES <= set(tables)


def test_init_is_idempotent(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with connect(db) as conn:
        conn.execute("INSERT INTO settings (key, value) VALUES ('paused', 'false')")
    init_db(db)  # must not fail or wipe data
    with connect(db) as conn:
        assert conn.execute("SELECT value FROM settings WHERE key = 'paused'").fetchone()[0] == "false"


def test_creates_parent_directory(tmp_path):
    db = tmp_path / "nested" / "dir" / "agent.db"
    init_db(db)
    assert db.exists()


def test_foreign_keys_enforced(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with connect(db) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO applications (id, job_id, status) VALUES ('a1', 'no-such-job', 'preparing')")


def test_one_application_per_job(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with connect(db) as conn:
        conn.execute("INSERT INTO jobs (id, source, company, title, url, first_seen, last_seen) "
                     "VALUES ('j1', 'greenhouse', 'Acme', 'Data Intern', 'https://x', '2026-11-07', '2026-11-07')")
        conn.execute("INSERT INTO applications (id, job_id, status) VALUES ('a1', 'j1', 'preparing')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO applications (id, job_id, status) VALUES ('a2', 'j1', 'preparing')")


def test_init_db_adds_new_columns_to_an_existing_database(tmp_path):
    import sqlite3
    from db.database import ADDED_COLUMNS, connect, init_db

    p = tmp_path / "old.db"
    old = sqlite3.connect(p)
    old.execute("CREATE TABLE emails (gmail_id TEXT PRIMARY KEY, subject TEXT)")
    old.execute("INSERT INTO emails VALUES ('a', 'kept')")
    old.commit()
    old.close()
    init_db(p)
    init_db(p)                                                     # twice: still fine
    conn = connect(p)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(emails)")}
    assert {n for n, _ in ADDED_COLUMNS["emails"]} <= cols
    assert conn.execute("SELECT subject FROM emails").fetchone()[0] == "kept"
    conn.close()
