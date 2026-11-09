"""Apply a classified email to the database (DESIGN §7.3, D42). Gmail changes are in organize.py.

Every outcome lives in the `emails`, `applications`, `jobs` and `action_log` tables, and the
dashboard links each email back to Gmail.

- received: link to the user's application, or create one (status `submitted`, D42). The job is
  the collected one when company + role match, otherwise a `manual` job row.
- rejection / assessment / interview / offer: move the matched application forward. Status never
  moves backwards, and rejected / dismissed / offer applications are not changed by later mail.
- request_info: recorded on the application as its latest event; status unchanged.
- No matching application (or the model failed): the email waits in 待确认 for the user.
- suspicious, linkedin_*, other: stored only (the dashboard shows suspicious ones).
Every status change and every application created is written to `action_log` with the
previous status, so the dashboard can undo it.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime

from mail.classify import EmailVerdict
from mail.fetch import EmailMsg
from mail.match import find_application, find_job, manual_job_id

APP_EVENTS = {"received", "rejection", "assessment", "interview", "request_info", "offer"}
STATUS_FOR = {"received": "submitted", "assessment": "assessment", "interview": "interview", "offer": "offer",
              "rejection": "rejected"}
RANK = {"preparing": 0, "needs_answer": 0, "needs_takeover": 0, "ready": 0,
        "submitted": 1, "assessment": 2, "interview": 3, "offer": 4}
FROZEN = {"rejected", "dismissed", "offer"}


def gmail_link(gmail_id: str, account: str | None) -> str:
    """Opens the message in Gmail on the web; `account` picks the right signed-in account."""
    return f"https://mail.google.com/mail/u/{account or 0}/#all/{gmail_id}"


def next_status(current: str, category: str) -> str | None:
    """The new status, or None to leave it."""
    new = STATUS_FOR.get(category)
    if new is None or current in FROZEN:
        return None
    if new == "rejected":
        return "rejected"
    return new if RANK[new] > RANK.get(current, 0) else None


def _log(conn, now: str, action: str, app_id: str | None, detail: dict, actor: str = "agent") -> None:
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, ?, ?, ?, ?)",
                 (now, actor, action, app_id, json.dumps(detail, ensure_ascii=False)))


def create_application(conn, company: str, role: str | None, at: str, now: str, *, gmail_id: str | None = None,
                       account: str | None = None, actor: str = "agent") -> str:
    """A `submitted` application for company + role: on the collected job when it matches, otherwise on a
    `manual` job row (D42). Returns the existing application if that job already has one."""
    job_id = find_job(conn, company, role)
    if job_id is None:
        job_id = manual_job_id(company, role)
        title = role or ""                           # the dashboard shows "role not named"
        conn.execute(
            """INSERT OR IGNORE INTO jobs (id, source, ats, company, title, url, job_type, first_seen, last_seen, is_open)
               VALUES (?, 'manual', 'other', ?, ?, ?, ?, ?, ?, 1)""",
            (job_id, company, title, gmail_link(gmail_id, account) if gmail_id else "",
             "intern" if "intern" in title.lower() else None, now, now))
    return application_for_job(conn, job_id, at, now, source="email" if gmail_id else "user", actor=actor,
                               detail={"gmail_id": gmail_id} if gmail_id else {})


def application_for_job(conn, job_id: str, at: str, now: str, source: str, actor: str, detail: dict | None = None) -> str:
    existing = conn.execute("SELECT id FROM applications WHERE job_id = ?", (job_id,)).fetchone()
    if existing:
        return existing["id"]
    app_id = uuid.uuid4().hex
    conn.execute("""INSERT INTO applications (id, job_id, status, submitted_at, last_event, last_event_at, last_event_source)
                    VALUES (?, ?, 'submitted', ?, ?, ?, ?)""",
                 (app_id, job_id, at, "received" if source == "email" else "applied", at, source))
    _log(conn, now, "application_created", app_id, {"from": source, "job_id": job_id, **(detail or {})}, actor)
    return app_id


def apply_email(conn: sqlite3.Connection, m: EmailMsg, v: EmailVerdict | None, now: datetime,
                account: str | None = None) -> dict:
    """Store one email and its effect. Returns {"category", "application_id", "status_change", "pending"}."""
    ts = now.isoformat(timespec="seconds")
    app_id, change = None, None
    if v is not None and v.category in APP_EVENTS:
        app_id = find_application(conn, v.company, v.role)
        if app_id is None and v.category == "received" and v.company:
            app_id = create_application(conn, v.company, v.role, m.received_at, ts, gmail_id=m.gmail_id, account=account)
        if app_id is not None:
            cur = conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()["status"]
            new = next_status(cur, v.category)
            conn.execute("UPDATE applications SET last_event = ?, last_event_at = ?, last_event_source = 'email' "
                         "WHERE id = ? AND (last_event_at IS NULL OR last_event_at <= ?)",
                         (v.category, m.received_at, app_id, m.received_at))
            if new and new != cur:
                conn.execute("UPDATE applications SET status = ? WHERE id = ?", (new, app_id))
                if new == "submitted":
                    conn.execute("UPDATE applications SET submitted_at = COALESCE(submitted_at, ?) WHERE id = ?",
                                 (m.received_at, app_id))
                _log(conn, ts, "status_change", app_id, {"from": cur, "to": new, "source": "email", "gmail_id": m.gmail_id})
                change = (cur, new)
    conn.execute(
        """INSERT INTO emails (gmail_id, thread_id, received_at, sender, subject, category, company, role, application_id,
                               confidence, processed_at, summary, deadline, classified_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(gmail_id) DO NOTHING""",
        (m.gmail_id, m.thread_id, m.received_at, m.sender, m.subject, v and v.category, v and v.company, v and v.role,
         app_id, v and v.confidence, ts,
         json.dumps({"zh": v.summary_zh, "en": v.summary_en}, ensure_ascii=False) if v else None,
         v and v.deadline and v.deadline.isoformat(), v and v.by))
    conn.commit()
    pending = v is None or (v.category in APP_EVENTS and app_id is None)
    return {"category": v.category if v else None, "application_id": app_id, "status_change": change, "pending": pending}
