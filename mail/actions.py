"""Apply a classified email to the database (DESIGN §7.3, D42, D45).

Gmail is never changed (D45): every outcome lives in the `emails`, `applications`, `jobs` and
`action_log` tables, and the dashboard links each email back to Gmail.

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


def _log(conn, now: str, action: str, app_id: str | None, detail: dict) -> None:
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'agent', ?, ?, ?)",
                 (now, action, app_id, json.dumps(detail, ensure_ascii=False)))


def _create_application(conn, m: EmailMsg, v: EmailVerdict, now: str, account: str | None) -> str:
    job_id = find_job(conn, v.company, v.role)
    if job_id is None:
        job_id = manual_job_id(v.company, v.role)
        role = v.role or "(role not named in the email)"
        conn.execute(
            """INSERT OR IGNORE INTO jobs (id, source, ats, company, title, url, job_type, first_seen, last_seen, is_open)
               VALUES (?, 'manual', 'other', ?, ?, ?, ?, ?, ?, 1)""",
            (job_id, v.company, role, gmail_link(m.gmail_id, account),
             "intern" if "intern" in role.lower() else None, now, now))
    existing = conn.execute("SELECT id FROM applications WHERE job_id = ?", (job_id,)).fetchone()
    if existing:
        return existing["id"]
    app_id = uuid.uuid4().hex
    conn.execute("""INSERT INTO applications (id, job_id, status, submitted_at, last_event, last_event_at, last_event_source)
                    VALUES (?, ?, 'submitted', ?, 'received', ?, 'email')""", (app_id, job_id, m.received_at, m.received_at))
    _log(conn, now, "application_created", app_id, {"from": "email", "gmail_id": m.gmail_id, "job_id": job_id})
    return app_id


def apply_email(conn: sqlite3.Connection, m: EmailMsg, v: EmailVerdict | None, now: datetime,
                account: str | None = None) -> dict:
    """Store one email and its effect. Returns {"category", "application_id", "status_change", "pending"}."""
    ts = now.isoformat(timespec="seconds")
    app_id, change = None, None
    if v is not None and v.category in APP_EVENTS:
        app_id = find_application(conn, v.company, v.role)
        if app_id is None and v.category == "received" and v.company:
            app_id = _create_application(conn, m, v, ts, account)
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
