"""Hiring-site accounts (D9, D83, D84).

The username is the application email from the knowledge base; the password lives only in
`personal/accounts.yaml` (one shared `default_password`, per-site overrides under `accounts`). Nothing here
logs, prints or returns a password inside a dict that could be logged; the database `accounts` table keeps
the site and the username only.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import yaml

from agent.paths import PERSONAL_DIR

ACCOUNTS_FILE = PERSONAL_DIR / "accounts.yaml"


class NoPassword(Exception):
    """personal/accounts.yaml is missing or has no password for this site."""


def site_key(url: str) -> str:
    """One account per Workday tenant: the host, e.g. copart.wd12.myworkdayjobs.com."""
    return (urlparse(url).hostname or "").lower()


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def password_for(site: str, path: Path = ACCOUNTS_FILE) -> str:
    data = _load(path)
    own = ((data.get("accounts") or {}).get(site) or {}).get("password")
    pw = own or data.get("default_password")
    if not pw:
        raise NoPassword(f"no password for {site} in {path.name}")
    return str(pw)


def meets_workday_rules(pw: str) -> bool:
    """Workday's usual rules: 8+ characters, upper, lower, digit, special."""
    return (len(pw) >= 8 and bool(re.search(r"[A-Z]", pw)) and bool(re.search(r"[a-z]", pw))
            and bool(re.search(r"\d", pw)) and bool(re.search(r"[^A-Za-z0-9]", pw)))


def username(conn: sqlite3.Connection) -> str | None:
    """The application email (knowledge base, fixed category)."""
    r = conn.execute("SELECT answer FROM kb_entries WHERE lower(question) IN ('email', 'email address') "
                     "AND company IS NULL ORDER BY id LIMIT 1").fetchone()
    return r[0].strip() if r and r[0] else None


def known(conn: sqlite3.Connection, ats: str, site: str) -> bool:
    return conn.execute("SELECT 1 FROM accounts WHERE ats = ? AND company = ?", (ats, site)).fetchone() is not None


def record(conn: sqlite3.Connection, ats: str, site: str, user: str, now: datetime, app_id: str | None,
           created: bool) -> None:
    """Remember the site (no password) and write the action log: created a new account or signed in."""
    conn.execute("INSERT OR IGNORE INTO accounts (ats, company, username, created_at) VALUES (?, ?, ?, ?)",
                 (ats, site, user, now.isoformat(timespec="seconds")))
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'agent', ?, ?, ?)",
                 (now.isoformat(timespec="seconds"), "account_created" if created else "account_signed_in", app_id,
                  json.dumps({"ats": ats, "site": site})))


def save_password(site: str, password: str, path: Path = ACCOUNTS_FILE) -> None:
    """Store a site's own password (after the user signs in by hand to an older account, D84)."""
    data = _load(path)
    data.setdefault("accounts", {})
    data["accounts"] = data["accounts"] or {}
    data["accounts"].setdefault(site, {})["password"] = password
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:                                    # Windows
        pass
